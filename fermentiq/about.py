"""Project and author details shown in the app, reports and README."""

NAME = "FermentIQ"
AUTHOR = "Mohammad Hommam Ijaz"
GITHUB_URL = "https://github.com/mhommii"
LINKEDIN_URL = "https://www.linkedin.com/in/mohammad-hommam-ijaz/"


def address(url):
    """The way an address is written on paper: 'github.com/mhommii'."""
    return url.removeprefix("https://").removeprefix("www.").rstrip("/")
