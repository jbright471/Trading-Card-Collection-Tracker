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

COMIC_GAME = "CMC"

# The 0.5-10.0 comic scale shared by CGC, CBCS, and PGX, best grade first.
COMIC_SCALE = {
    "10.0": "GEM MINT",
    "9.9": "MINT",
    "9.8": "NM/M",
    "9.6": "NM+",
    "9.4": "NM",
    "9.2": "NM-",
    "9.0": "VF/NM",
    "8.5": "VF+",
    "8.0": "VF",
    "7.5": "VF-",
    "7.0": "F/VF",
    "6.5": "F+",
    "6.0": "F",
    "5.5": "F-",
    "5.0": "VG/F",
    "4.5": "VG+",
    "4.0": "VG",
    "3.5": "VG-",
    "3.0": "G/VG",
    "2.5": "G+",
    "2.0": "G",
    "1.8": "G-",
    "1.5": "FR/G",
    "1.0": "FR",
    "0.5": "PR",
}
COMIC_GRADERS = ("CGC", "CBCS", "PGX", "GRADED")

# Label types after the grade, as in `{CGC 9.8 SIGNATURE}`. A blank type is a Universal label.
COMIC_LABEL_TYPES = {
    "": "Universal",
    "SIGNATURE": "Signature",
    "QUALIFIED": "Qualified",
    "RESTORED": "Restored",
}
_LABEL_TYPE_ALIASES = {
    "UNIVERSAL": "",
    "BLUE": "",
    "SS": "SIGNATURE",
    "SIG": "SIGNATURE",
    "SIGNED": "SIGNATURE",
    "Q": "QUALIFIED",
    "R": "RESTORED",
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
    comic: bool = False

    @property
    def grade_number(self):
        return self.grade.partition(" ")[0]

    @property
    def label_type(self):
        """SIGNATURE, QUALIFIED, or RESTORED for comics; blank for a Universal label or a card."""
        return self.grade.partition(" ")[2] if self.comic else ""

    @property
    def label(self):
        if self.comic:
            kind = self.label_type
            return f"{COMIC_SCALE[self.grade_number]}{f' {kind}' if kind else ''}"
        return GRADERS[self.grader][self.grade]

    def token(self):
        cert = f" #{self.cert}" if self.cert else ""
        value = f" = {self.value:.2f}" if self.value is not None else ""
        return f"{{{self.grader} {self.grade}{cert}{value}}}"


def make_slab(grader, grade, cert="", value=None, game=""):
    """Validate user input and return a Slab, or None when no grader is given.

    Comics (`game` CMC) use the 0.5-10.0 comic scale and an optional label type.
    """
    grader = str(grader or "").strip().upper()
    if not grader:
        return None
    comic = str(game or "").upper() == COMIC_GAME
    if grader not in (COMIC_GRADERS if comic else GRADERS):
        raise ValueError(f"Unknown grading company: {grader}")
    grade = " ".join(str(grade or "").upper().split())
    if comic:
        grade = _comic_grade(grade)
        if grade.partition(" ")[0] not in COMIC_SCALE:
            raise ValueError(f"Comics do not use grade {grade or '(blank)'}")
    elif grade not in GRADERS[grader]:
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
    return Slab(grader, grade, cert, value, comic)


def _comic_grade(grade):
    """Write comic grades the usual way (`9`, `9.0` -> `9.0`) and name the label type."""
    number, _, kind = grade.partition(" ")
    try:
        number = f"{float(number):.1f}"
    except ValueError:
        return grade
    kind = _LABEL_TYPE_ALIASES.get(kind, kind)
    if kind not in COMIC_LABEL_TYPES:
        raise ValueError(f"Unknown comic label type: {kind}")
    return f"{number} {kind}".strip()


def split_slab(line, game=""):
    """Remove a slab token from a line. Unrecognized braces stay in the text."""
    for match in _SLAB_PATTERN.finditer(line):
        try:
            slab = make_slab(match["grader"], match["grade"], match["cert"], match["value"], game)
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
        "label_type": slab.label_type if slab else "",
        "cert": slab.cert if slab else "",
        "graded_value": slab.value if slab else None,
    }


def grade_options():
    """Grader choices for the browser, as ordered pairs so JSON that sorts keys keeps them in order.

    `cards` and `comics` are [grader, [[grade, label], ...]] lists; `label_types` is [[type, name], ...].
    """
    comic_grades = [list(pair) for pair in COMIC_SCALE.items()]
    return {
        "cards": [[grader, [list(pair) for pair in grades.items()]] for grader, grades in GRADERS.items()],
        "comics": [[grader, comic_grades] for grader in COMIC_GRADERS],
        "label_types": [list(pair) for pair in COMIC_LABEL_TYPES.items()],
    }
