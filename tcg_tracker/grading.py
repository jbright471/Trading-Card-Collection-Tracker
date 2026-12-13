"""Graded-card ("slab") details stored in a collection line as `{PSA 10 #12345678 = 120.00}`."""
import math
import re
from dataclasses import dataclass

_SCALE = {
    "10": "GEM MINT",
    "9.5": "MINT+",
    "9": "MINT",
    "8.5": "NM-MT+",
    "8": "NM-MT",
    "7.5": "NM+",
    "7": "NM",
    "6.5": "EX-MT+",
    "6": "EX-MT",
    "5.5": "EX+",
    "5": "EX",
    "4.5": "VG-EX+",
    "4": "VG-EX",
    "3.5": "VG+",
    "3": "VG",
    "2.5": "GOOD+",
    "2": "GOOD",
    "1.5": "FAIR",
    "1": "POOR",
}

# Grade -> label wording for each company, best grade first. GRADED means the company is not recorded.
GRADERS = {
    "PSA": {"10": "GEM MT", **{grade: label for grade, label in _SCALE.items() if grade not in {"10", "9.5"}}},
    "BGS": {"10 BLACK": "BLACK LABEL", "10": "PRISTINE", "9.5": "GEM MINT", **{
        grade: label for grade, label in _SCALE.items() if grade not in {"10", "9.5"}
    }},
    "CGC": {"10 PRISTINE": "PRISTINE", **_SCALE},
    "SGC": {"10 PRISTINE": "PRISTINE", **_SCALE},
    "TAG": {"10 PRISTINE": "PRISTINE", **_SCALE},
    "ACE": {grade: label for grade, label in _SCALE.items() if "." not in grade},
    "GRADED": dict(_SCALE),
}

_SLAB_PATTERN = re.compile(
    r"\s*\{\s*(?P<grader>[A-Za-z]+)\s+(?P<grade>\d+(?:\.\d)?(?:\s+[A-Za-z]+)?)"
    r"(?:\s+#(?P<cert>[A-Za-z0-9-]+))?(?:\s*=\s*(?P<value>\d+(?:\.\d+)?))?\s*\}"
)


@dataclass(frozen=True)
class Slab:
    grader: str
    grade: str
    cert: str = ""
    value: float | None = None

    @property
    def label(self):
        return GRADERS[self.grader][self.grade]

    def token(self):
        cert = f" #{self.cert}" if self.cert else ""
        value = f" = {self.value:.2f}" if self.value is not None else ""
        return f"{{{self.grader} {self.grade}{cert}{value}}}"


def make_slab(grader, grade, cert="", value=None):
    """Validate user input and return a Slab, or None when no grader is given."""
    grader = str(grader or "").strip().upper()
    if not grader:
        return None
    if grader not in GRADERS:
        raise ValueError(f"Unknown grading company: {grader}")
    grade = " ".join(str(grade or "").upper().split())
    if grade not in GRADERS[grader]:
        raise ValueError(f"{grader} does not use grade {grade or '(blank)'}")
    cert = str(cert or "").strip().lstrip("#")
    if cert and not re.fullmatch(r"[A-Za-z0-9-]{1,32}", cert):
        raise ValueError("Cert number can only contain letters, numbers, and dashes")
    if value in (None, ""):
        value = None
    else:
        value = float(value)
        if not math.isfinite(value) or value < 0:
            raise ValueError("Graded value must be zero or more")
        value = round(value, 2)
    return Slab(grader, grade, cert, value)


def split_slab(line):
    """Remove a slab token from a line. Unrecognized braces stay in the text."""
    for match in _SLAB_PATTERN.finditer(line):
        try:
            slab = make_slab(match["grader"], match["grade"], match["cert"], match["value"])
        except ValueError:
            continue
        return slab, " ".join(f"{line[:match.start()]} {line[match.end():]}".split())
    return None, line


def slab_fields(slab):
    """Flat card fields used by the dashboard and saved state."""
    return {
        "grader": slab.grader if slab else "",
        "grade": slab.grade if slab else "",
        "grade_label": slab.label if slab else "",
        "cert": slab.cert if slab else "",
        "graded_value": slab.value if slab else None,
    }


def grade_options():
    """Ordered [grader, [[grade, label], ...]] pairs, safe for JSON that sorts keys."""
    return [[grader, [list(pair) for pair in grades.items()]] for grader, grades in GRADERS.items()]
