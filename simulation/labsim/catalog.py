"""The simulated laboratory: departments, instruments and tests.

Units and reference ranges are typical adult textbook values, simplified. Result spreads,
run times and instrument counts are invented to give plausible workloads. None of this is
clinical reference material.
"""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class TestDefinition:
    __test__ = False  # The name starts with "Test", but this is not a pytest class.

    code: str
    category: str
    unit: str
    decimals: int
    median: float
    spread: float  # standard deviation of log(result)
    reference: tuple[float, float] | None
    minutes: float  # median run time
    order_rate: float  # chance that a sample sent to the department needs this test
    # Other units a source might report, with the factor that converts into them.
    alternatives: dict[str, float] = field(default_factory=dict)


@dataclass(frozen=True)
class Department:
    code: str
    name: str
    sample_share: float
    instruments: int
    channels: int  # tests one instrument can run at the same time
    tests: tuple[TestDefinition, ...]


T = TestDefinition

DEPARTMENTS: tuple[Department, ...] = (
    Department("HEM", "hematology", 0.35, instruments=2, channels=1, tests=(
        T("HGB", "Blood count", "g/dL", 1, 13.8, 0.11, (12.0, 17.0), 4, 0.95, {"g/L": 10.0}),
        T("WBC", "Blood count", "10^9/L", 1, 7.0, 0.30, (4.0, 11.0), 4, 0.90, {"10^3/uL": 1.0}),
        T("PLT", "Blood count", "10^9/L", 0, 245, 0.25, (150, 400), 4, 0.85, {"10^3/uL": 1.0}),
        T("PT", "Coagulation", "s", 1, 12.3, 0.08, (11.0, 13.5), 6, 0.25),
    )),
    Department("CHE", "clinical chemistry", 0.35, instruments=2, channels=2, tests=(
        T("GLU", "Metabolic", "mg/dL", 0, 92, 0.18, (70, 99), 8, 0.80, {"mmol/L": 1 / 18.016}),
        T("CRE", "Metabolic", "mg/dL", 2, 0.90, 0.25, (0.60, 1.30), 8, 0.75, {"umol/L": 88.42}),
        T("NA", "Electrolytes", "mmol/L", 0, 140, 0.018, (135, 145), 6, 0.70, {"mEq/L": 1.0}),
        T("K", "Electrolytes", "mmol/L", 1, 4.2, 0.09, (3.5, 5.1), 6, 0.70, {"mEq/L": 1.0}),
        T("ALT", "Liver function", "U/L", 0, 24, 0.45, (7, 56), 10, 0.45),
    )),
    Department("IMM", "immunology", 0.18, instruments=2, channels=2, tests=(
        T("TSH", "Thyroid", "mIU/L", 2, 1.80, 0.45, (0.40, 4.50), 28, 0.60, {"uIU/mL": 1.0}),
        T("FER", "Iron studies", "ng/mL", 0, 85, 0.65, (15, 300), 32, 0.35, {"ug/L": 1.0}),
        T("CRP", "Inflammation", "mg/L", 1, 2.0, 0.80, (0.0, 5.0), 25, 0.40, {"mg/dL": 0.1}),
        T("IGE", "Allergy", "IU/mL", 0, 40, 0.80, (0, 100), 40, 0.15),
    )),
    Department("MOL", "molecular diagnostics", 0.12, instruments=2, channels=3, tests=(
        T("COV", "Respiratory PCR", "Ct", 1, 26.0, 0.18, None, 80, 0.45),
        T("FLU", "Respiratory PCR", "Ct", 1, 27.0, 0.18, None, 80, 0.35),
        T("HBV", "Viral load", "log10 IU/mL", 2, 3.20, 0.30, None, 110, 0.20),
        T("HIV", "Viral load", "copies/mL", 0, 1500, 1.40, None, 120, 0.15),
    )),
)  # fmt: skip

TESTS: tuple[TestDefinition, ...] = tuple(t for d in DEPARTMENTS for t in d.tests)

# Relative number of samples collected in each hour of the day: a peak from 07:00 to 11:00,
# a smaller one after lunch, and a quiet night.
HOURLY_PROFILE: tuple[float, ...] = (
    1.0, 0.8, 0.7, 0.7, 1.0, 2.5, 6.0, 10.5, 12.0, 11.0, 9.0, 7.0,
    5.5, 6.0, 6.5, 5.5, 4.0, 3.0, 2.2, 1.8, 1.5, 1.3, 1.2, 1.1,
)  # fmt: skip


def laboratory_id(index: int) -> str:
    return f"LAB-{index + 1:02d}"


def instrument_id(laboratory: int, department: Department, index: int) -> str:
    return f"{laboratory_id(laboratory)}-{department.code}-{index + 1:02d}"
