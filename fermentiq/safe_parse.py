"""The one front door for untrusted uploads: check the file, then parse it in a separate process.

Why a separate process: a malicious or huge PDF can make the PDF library spin for minutes. Running the
parser in a child process lets the app stop it after a time limit, so one bad file can't freeze the app
for every visitor. The file's bytes go to the child through an in-memory pipe, never to disk, and
nothing about the file is logged.
"""

import io
import multiprocessing as mp
import threading

import pdfplumber

from .parse_record import RecordError, parse_record

try:
    import resource
except ImportError:  # Windows can't cap a process's memory; the page and time limits still hold there
    resource = None

MAX_PAGES = 30  # the typed batch record is about 10 pages
TIMEOUT_S = 20  # the sample parses in about 1.5 s
MEMORY_LIMIT_BYTES = 1024 ** 3  # the child may grow 1 GB past its start-up size, so a "PDF bomb" can't
                                # use up the server's memory (start-up size differs between machines)
MAX_PARALLEL = 2  # at most this many PDFs are read at once, across all visitors (each child may use 1 GB)
QUEUE_WAIT_S = 30  # how long a visitor waits for a free slot before being asked to try again
_slots = threading.BoundedSemaphore(MAX_PARALLEL)  # Streamlit runs every session in one process
PDF_SIGNATURE = b"%PDF-"

NOT_A_PDF = "This file isn't a PDF. Upload the typed batch record saved as a PDF"
UNREADABLE = "The file couldn't be read. Make sure it's the typed batch record PDF, not a scan or photo"


class UploadRejected(ValueError):
    """A plain-language reason, safe to show to the visitor."""


def check_pdf_bytes(data):
    """A real PDF starts with %PDF- (readers allow some junk before it, so look in the first 1 KB)."""
    if PDF_SIGNATURE not in data[:1024]:
        raise UploadRejected(NOT_A_PDF)


def _parse_in_child(payload):
    data, name, max_pages = payload
    with pdfplumber.open(io.BytesIO(data)) as pdf:
        pages = len(pdf.pages)
    if pages > max_pages:
        raise UploadRejected(f"The file has {pages} pages; the limit is {max_pages}. "
                         "Upload only the batch record")
    return parse_record(io.BytesIO(data), source_name=name)


def _address_space_now():
    """This process's virtual memory size in bytes (0 if the system doesn't say)."""
    try:
        with open("/proc/self/status") as status:
            for line in status:
                if line.startswith("VmSize:"):
                    return int(line.split()[1]) * 1024
    except OSError:
        pass
    return 0


def _child_main(file, answer, worker, memory_limit):
    """What the child does: take the file from one pipe, run the worker and answer through the other."""
    try:
        payload = file.recv()
        # numpy and friends reserve address space per CPU core at import, so the start-up size depends on
        # the machine: cap the growth on top of it, not the absolute size. MemoryError past this.
        start_size = _address_space_now()
        if resource and start_size:  # known on Linux, where the live app runs
            resource.setrlimit(resource.RLIMIT_AS, (start_size + memory_limit,) * 2)
        answer.send(("ok", worker(payload)))
    except (UploadRejected, RecordError) as error:  # only FermentIQ's own plain-language messages
        answer.send(("rejected", str(error)))
    except MemoryError:
        answer.send(("failed", "memory"))
    except BaseException as error:  # library errors can quote file bytes: send only the error's type name
        answer.send(("failed", type(error).__name__))
    finally:
        answer.close()


def _hand_over(pipe, payload):
    """Send the file to the child. Runs beside _run, because a child that stopped reading would block it."""
    try:
        pipe.send(payload)
    except Exception:  # the child is gone; _run hears that from the other pipe
        pass
    finally:
        pipe.close()


def _unreadable(code):
    """The generic message plus a short code (an error type, never file content) to tell failures apart."""
    return UploadRejected(f"{UNREADABLE}. Error code: {code}")


def run_in_child(worker, payload, timeout_s, memory_limit=MEMORY_LIMIT_BYTES, queue_wait_s=QUEUE_WAIT_S):
    """Run worker(payload) in a fresh process; stop it after timeout_s seconds or at memory_limit bytes.

    Waits for one of MAX_PARALLEL slots first, so many uploads at once can't run the server out of memory.
    """
    if not _slots.acquire(timeout=queue_wait_s):
        raise UploadRejected("The app is busy reading other files. Please try again in a minute")
    try:
        return _run(worker, payload, timeout_s, memory_limit)
    finally:
        _slots.release()


def _run(worker, payload, timeout_s, memory_limit):
    ctx = mp.get_context("spawn")  # a clean interpreter: safe next to Streamlit's threads
    answer, child_answer = ctx.Pipe(duplex=False)
    child_file, file = ctx.Pipe(duplex=False)
    # The file isn't one of the arguments: start() waits until the child has read them all, so with a file among
    # them a child that died while starting would be waited for without end, whatever the time limit.
    child = ctx.Process(target=_child_main, args=(child_file, child_answer, worker, memory_limit), daemon=True)
    try:
        child.start()
    except Exception as error:  # the server couldn't start a process at all
        for pipe in (answer, child_answer, child_file, file):
            pipe.close()
        raise _unreadable(f"start-{type(error).__name__}") from None
    child_answer.close()  # with only its own ends open, the parent notices at once when the child dies
    child_file.close()
    sender = threading.Thread(target=_hand_over, args=(file, payload), daemon=True)
    sender.start()
    try:
        if not answer.poll(timeout_s):
            raise UploadRejected(f"The file took too long to read (limit {timeout_s} s). "
                                 "Upload only the typed batch record")
        try:
            status, value = answer.recv()
        except EOFError:  # the child died (for example killed for memory) before answering
            raise _unreadable(f"crash-{child.exitcode}" if child.exitcode is not None else "crash") from None
    finally:
        answer.close()
        if child.is_alive():
            child.kill()
        child.join()
        sender.join(1)  # ends by itself now that nobody reads the other end
    if status == "rejected":
        raise UploadRejected(value)
    if status == "failed":
        raise _unreadable(value)
    return value


def parse_upload(data, name, max_pages=MAX_PAGES, timeout_s=TIMEOUT_S):
    """Check and parse an uploaded file held in memory. Raises UploadRejected with a visitor-safe reason."""
    check_pdf_bytes(data)
    return run_in_child(_parse_in_child, (data, name, max_pages), timeout_s)
