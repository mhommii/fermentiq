"""What each finding is called, and what to do about it: one plain Good Documentation Practice (GDP) step per check.

Fixed text written by people, not generated: the numbers in a finding come from checks.py, and this only says how to
correct the record. Every check needs a name and a step (a test enforces it).
"""

ISSUE_NAMES = {
    "missing_reading": "Missing or unclear reading",
    "pellet_calc": "Pellet weight calculation",
    "pellet_negative": "Impossible pellet weight",
    "copied_value": "Possible copied value",
    "od_not_diluted": "OD not diluted",
    "od_near_saturation": "OD near instrument limit",
    "od_corrected_calc": "Corrected OD calculation",
    "od_corrected_missing": "Corrected OD missing",
    "od_corrected_na": "Corrected OD recorded as N/A",
    "od_replicate_missing": "OD replicate not measured",
    "time_vs_clock": "Time point vs clock time",
    "time_cross_page": "Time point differs between pages",
    "time_units": "Time point without units",
    "ph_offset": "pH probe vs meter offset",
    "temp_deviation": "Temperature out of range",
    "setpoint_change": "Setpoint changed",
    "pellet_vs_od": "Pellet weight doesn't track OD",
    "gram_inconsistent": "Gram stain inconsistent with organism",
    "gram_selection_missing": "Gram stain Y/N not selected",
    "highlight_selection": "Choice marked by highlighting",
    "initials_missing": "Missing initials",
    "self_verified": "Operator verified own entry",
    "initials_unknown": "Initials not on member list",
    "serial_blank": "Equipment serial number blank",
    "unused_rows": "Unused rows not struck through",
    "date_format": "Date format",
    "units_in_value": "Units inside numeric cells",
    "inconsistent_terms": "Inconsistent terminology",
    "blank_cells": "Blank cells (should be N/A)",
}

# How every correction below is made on a paper record: never erase, overwrite or use correction fluid.
CORRECTION = "strike through the wrong entry with one line, write the correct value beside it, then initial and date"

HOW_TO_FIX = {
    "missing_reading": "Take the value from the logbook or instrument file and enter it as a late entry. If there is no "
                       "such record, write 'not recorded'. Initial and date it, and never estimate a value.",
    "pellet_calc": f"Recalculate (tube + pellet) − tube, {CORRECTION}.",
    "pellet_negative": "Check the balance log or re-weigh if the tube still exists; if neither is possible, "
                       "keep the value, add a note that it is invalid, and exclude it from the analysis.",
    "copied_value": "Check the empty-tube weight against the balance printout or logbook; if it was copied, "
                    "correct it with one line, initials and date, or note that the true value is unknown.",
    "od_not_diluted": "Repeat the reading on a diluted sample if any is left; otherwise mark the value "
                      "as above the linear range and note it.",
    "od_near_saturation": "Next run, dilute any sample reading above the warning level; for this run, note "
                          "that these values may be underestimated.",
    "od_corrected_calc": f"Recalculate absorbance × dilution factor, {CORRECTION}.",
    "od_corrected_missing": "Calculate the corrected OD (absorbance × dilution factor) and enter it, "
                            "initialled and dated as a late entry.",
    "od_corrected_na": "Write the undiluted value as the corrected OD (dilution factor 1) instead of N/A, "
                       "initialled and dated.",
    "od_replicate_missing": "Measure a second replicate in future runs; for this run, write 'not measured' "
                            "with initials and date instead of N/A.",
    "time_vs_clock": f"Check the time point against the clock time and the run start, then {CORRECTION}.",
    "time_cross_page": "Decide which page is right from the clock time, then correct the other page: "
                       f"{CORRECTION}.",
    "time_units": "Write the unit with every time point (for example 'T = 332 min'), initialled and dated.",
    "ph_offset": "Recalibrate the probe or the bench meter, record the calibration, and note which "
                 "reading was used for the analysis.",
    "temp_deviation": "Record the deviation with its start and end times and any action taken, "
                      "and assess its effect on growth.",
    "setpoint_change": "Write down why, when and by whom the setpoint was changed, initialled and dated.",
    "pellet_vs_od": "Check the centrifuge step and the balance; until fixed, use OD600, not pellet weight, "
                    "as the biomass measure.",
    "gram_inconsistent": "Re-check the Gram stain (decolorization time, reagents, a control organism) and "
                         "record the repeat result; if contamination is suspected, streak to confirm.",
    "gram_selection_missing": "Circle Y or N for every sample, initialled and dated as a late entry.",
    "highlight_selection": "Circle the choice instead of highlighting it: highlighting can be missed on copies.",
    "initials_missing": "The person who did the step adds initials and the date, marked as a late entry.",
    "self_verified": "Have a second person check the entry and initial it as the verifier.",
    "initials_unknown": "Add every person's initials to the member list on the first page, or correct "
                        "the initials, dated.",
    "serial_blank": "Write the bioreactor serial number from the equipment label, initialled and dated.",
    "unused_rows": "Strike through each unused row with one diagonal line, then initial and date it.",
    "date_format": f"Use the form's DD/MM/YY format: {CORRECTION}.",
    "units_in_value": "Keep units in the column header, not in the value cell.",
    "inconsistent_terms": "Use the same wording for the same result throughout the record.",
    "blank_cells": "Write N/A in every cell that does not apply, so nothing can be added later.",
}


def how_to_fix(check):
    return HOW_TO_FIX.get(check, "")
