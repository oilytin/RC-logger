from typing import Dict, List, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator


BMFA_A_MILESTONE_KEYS = frozenset({
    "a_preflight",
    "b_takeoff",
    "c_circuit",
    "d_figure_eight",
    "e_low_pass",
    "f_overshoot",
    "g_deadstick",
    "h_approach",
    "i_landing",
    "j_disarm",
    "k_postflight",
    "l_rules_qa",
})


# --- Request Payloads ---
class JoinPayload(BaseModel):
    display_name: str = ""


class SupportPayload(BaseModel):
    category: Literal["Privacy / Data Request", "Complaint", "Feedback / Bug"]
    message: str


class RoleUpdatePayload(BaseModel):
    role: Literal["member", "instructor", "admin"]


class LogPayload(BaseModel):
    event_type: str
    battery_ids: List[str] = []
    rx_battery_ids: List[str] = []
    model_id: Optional[str] = None
    transmitter_id: Optional[str] = None
    location_name: str = ""
    flight_mins: int = 0
    end_voltage: Optional[float] = None
    final_soc_pct: Optional[int] = Field(default=None, ge=0, le=100)
    mah_used: Optional[int] = None
    mah_estimated: Optional[bool] = False
    mah_replaced: Optional[int] = None
    cell_ir_mohms: Optional[str | float] = ""
    weather_summary: str = ""
    override_mode: Optional[str] = None
    override_note: str = ""
    photo_path: Optional[str] = None
    notes: str = ""
    timestamp: Optional[str] = None
    is_dual: bool = False
    instructor_id: Optional[str] = None
    trainee_id: Optional[str] = None
    trainee_label: str = ""
    training_session_id: Optional[str] = None


class TelemetryUpdatePayload(BaseModel):
    end_voltage: Optional[float] = None
    final_soc_pct: Optional[int] = Field(default=None, ge=0, le=100)
    mah_used: Optional[int] = None
    notes: Optional[str] = None


class BatteryPayload(BaseModel):
    id: Optional[str] = None
    short_code: str
    label: str
    chemistry: str = "LiPo"
    cell_count: int = 3
    parallel_count: int = 1
    capacity_mah: int = 2200
    charge_c: Optional[float] = None
    discharge_c: Optional[int] = None
    weight_g: Optional[int] = None
    pack_role: str = "flight"
    max_flights_per_charge: int = 1
    flights_since_charge: int = 0
    status: str = "READY"
    cycle_count: int = 0
    last_model_id: Optional[str] = None
    is_club_asset: bool = False
    photo_path: Optional[str] = None
    notes: str = ""


class ModelPayload(BaseModel):
    id: Optional[str] = None
    short_code: str
    name: str
    model_type: str = "Fixed-Wing"
    power_source: str = "Electric"
    min_cells: Optional[int] = None
    max_cells: Optional[int] = None
    packs_per_flight: int = 1
    min_mah: Optional[int] = None
    max_mah: Optional[int] = None
    rx_battery_id: Optional[str] = None
    rx_battery_2_id: Optional[str] = None
    preferred_battery_ids: List[str] = Field(default_factory=list)
    default_transmitter_id: Optional[str] = None
    default_flight_mins: int = 7
    weight_kg: Optional[float] = None
    official_id: str = ""
    total_flights: int = 0
    total_air_mins: int = 0
    is_club_asset: bool = False
    photo_path: Optional[str] = None
    notes: str = ""


class PreferredBatteryPayload(BaseModel):
    battery_id: str


class TransmitterPayload(BaseModel):
    id: Optional[str] = None
    short_code: str
    name: str
    protocol: str = ""
    total_hours: float = 0.0
    is_club_asset: bool = False
    photo_path: Optional[str] = None
    notes: str = ""


class LocationPayload(BaseModel):
    name: str
    latitude: float
    longitude: float
    radius_meters: int = 400
    site_type: str = "Outdoor"
    is_club_asset: Optional[bool] = False
    notes: str = ""


class LocationUpdatePayload(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    lat: Optional[float] = Field(default=None, ge=-90, le=90)
    lon: Optional[float] = Field(default=None, ge=-180, le=180)
    radius_m: Optional[int] = Field(default=None, ge=50, le=10000)
    latitude: Optional[float] = Field(default=None, ge=-90, le=90)
    longitude: Optional[float] = Field(default=None, ge=-180, le=180)
    radius_meters: Optional[int] = Field(default=None, ge=50, le=10000)
    site_type: Optional[str] = Field(default=None, max_length=40)
    notes: Optional[str] = Field(default=None, max_length=500)
    is_club_asset: Optional[bool] = None


class RetireAssetPayload(BaseModel):
    retire_reason: str = Field(default="", max_length=200)


class ClearLogsPayload(BaseModel):
    confirm: str


class MaintenanceRulePayload(BaseModel):
    asset_type: str
    asset_id: str
    title: str
    interval_flights: Optional[int] = Field(default=None, ge=1, le=10000)
    interval_hours: Optional[float] = Field(default=None, gt=0, le=10000)
    interval_days: Optional[int] = Field(default=None, ge=1, le=3650)


class MaintenanceLogPayload(BaseModel):
    asset_type: str
    asset_id: str
    rule_id: Optional[str] = None
    category: str = "General"
    summary: str
    photo_path: Optional[str] = None
    notes: str = ""


class InvitePayload(BaseModel):
    label: str = ""
    role: Literal["member", "instructor", "admin"] = "member"
    expires_hours: Optional[Literal[24, 168, 720]] = 168


class TrainingOptInPayload(BaseModel):
    in_training: bool


class TrainingSessionCreatePayload(BaseModel):
    trainee_id: str = Field(min_length=1, max_length=64)
    session_date: Optional[str] = Field(default=None, max_length=20)
    location_name: str = Field(default="", max_length=100)
    model_id: Optional[str] = Field(default=None, max_length=64)
    flight_count: Optional[int] = Field(default=None, ge=0, le=100)
    milestones: Dict[str, int] = Field(default_factory=dict)
    notes: str = Field(default="", max_length=2000)

    @field_validator("milestones")
    @classmethod
    def validate_milestones(cls, v: Dict[str, int]) -> Dict[str, int]:
        for key, rating in v.items():
            if key not in BMFA_A_MILESTONE_KEYS:
                raise ValueError(f"Unknown BMFA milestone key: {key}")
            if isinstance(rating, bool) or rating not in (0, 1, 2):
                raise ValueError(f"Milestone '{key}' rating must be 0, 1, or 2")
        return v


# --- Strict Pydantic Schemas for Safe JSON Backup Restoration ---
class ImportTx(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: Optional[str] = Field(default=None, max_length=64)
    short_code: str = Field(default="T01", max_length=10)
    name: str = Field(min_length=1, max_length=100)
    protocol: str = Field(default="", max_length=60)
    total_hours: float = Field(default=0.0, ge=0, le=100000)
    notes: str = Field(default="", max_length=1000)


class ImportBattery(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: Optional[str] = Field(default=None, max_length=64)
    short_code: str = Field(default="B01", max_length=10)
    label: str = Field(min_length=1, max_length=120)
    chemistry: str = Field(default="LiPo", max_length=20)
    cell_count: int = Field(default=3, ge=1, le=24)
    parallel_count: int = Field(default=1, ge=1, le=16)
    capacity_mah: int = Field(default=2200, ge=50, le=100000)
    charge_c: Optional[float] = Field(default=None, ge=0, le=50)
    discharge_c: Optional[int] = Field(default=None, ge=0, le=500)
    weight_g: Optional[int] = Field(default=None, ge=0, le=50000)
    pack_role: Literal["flight", "rx", "tx"] = "flight"
    max_flights_per_charge: int = Field(default=1, ge=1, le=100)
    flights_since_charge: int = Field(default=0, ge=0, le=500)
    status: Literal["READY", "FLOWN", "DISCHARGED", "STORAGE"] = "READY"
    cycle_count: int = Field(default=0, ge=0, le=10000)
    last_model_id: Optional[str] = Field(default=None, max_length=64)
    last_ir_mohms: str = Field(default="", max_length=120)
    last_mah_used: Optional[int] = Field(default=None, ge=0, le=100000)
    last_mah_replaced: Optional[int] = Field(default=None, ge=0, le=100000)
    status_updated_at: Optional[str] = Field(default=None, max_length=40)
    notes: str = Field(default="", max_length=1000)


class ImportModel(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: Optional[str] = Field(default=None, max_length=64)
    short_code: str = Field(default="M01", max_length=10)
    name: str = Field(min_length=1, max_length=120)
    model_type: str = Field(default="Fixed-Wing", max_length=60)
    power_source: str = Field(default="Electric", max_length=40)
    min_cells: Optional[int] = Field(default=None, ge=1, le=24)
    max_cells: Optional[int] = Field(default=None, ge=1, le=24)
    packs_per_flight: int = Field(default=1, ge=1, le=2)
    min_mah: Optional[int] = Field(default=None, ge=50, le=100000)
    max_mah: Optional[int] = Field(default=None, ge=50, le=100000)
    rx_battery_id: Optional[str] = Field(default=None, max_length=64)
    rx_battery_2_id: Optional[str] = Field(default=None, max_length=64)
    preferred_battery_ids: List[str] = Field(default_factory=list, max_length=200)
    default_transmitter_id: Optional[str] = Field(default=None, max_length=64)
    default_flight_mins: int = Field(default=7, ge=1, le=600)
    weight_kg: Optional[float] = Field(default=None, ge=0, le=500)
    official_id: str = Field(default="", max_length=60)
    total_flights: int = Field(default=0, ge=0, le=100000)
    total_air_mins: int = Field(default=0, ge=0, le=1000000)
    notes: str = Field(default="", max_length=1000)


class ImportLocation(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str = Field(min_length=1, max_length=100)
    latitude: float = Field(ge=-90, le=90)
    longitude: float = Field(ge=-180, le=180)
    radius_meters: int = Field(default=400, ge=50, le=10000)
    site_type: str = Field(default="Outdoor", max_length=40)
    notes: str = Field(default="", max_length=500)


class ImportLog(BaseModel):
    model_config = ConfigDict(extra="ignore")
    timestamp: str = Field(min_length=10, max_length=40)
    event_type: Literal["FLIGHT", "CHARGE", "STORAGE", "DISCHARGE", "IR_CHECK"]
    battery_id: Optional[str] = Field(default=None, max_length=64)
    model_id: Optional[str] = Field(default=None, max_length=64)
    transmitter_id: Optional[str] = Field(default=None, max_length=64)
    location_name: str = Field(default="", max_length=100)
    flight_mins: int = Field(default=0, ge=0, le=600)
    end_voltage: Optional[float] = Field(default=None, ge=0, le=200)
    per_cell_voltage: Optional[float] = Field(default=None, ge=0, le=10)
    mah_used: Optional[int] = Field(default=None, ge=0, le=100000)
    mah_replaced: Optional[int] = Field(default=None, ge=0, le=100000)
    capacity_pct: Optional[int] = Field(default=None, ge=0, le=500)
    cell_ir_mohms: str = Field(default="", max_length=120)
    override_note: str = Field(default="", max_length=200)
    weather_summary: str = Field(default="", max_length=120)
    notes: str = Field(default="", max_length=1000)


class ImportMaintRule(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: Optional[str] = Field(default=None, max_length=64)
    asset_type: Literal["model", "battery", "transmitter"]
    asset_id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=150)
    interval_flights: Optional[int] = Field(default=None, ge=1, le=10000)
    interval_hours: Optional[float] = Field(default=None, gt=0, le=10000)
    interval_days: Optional[int] = Field(default=None, ge=1, le=3650)
    last_done_at: Optional[str] = Field(default=None, max_length=40)
    last_done_flights: int = Field(default=0, ge=0, le=100000)
    last_done_hours: float = Field(default=0.0, ge=0, le=100000)


class ImportMaintLog(BaseModel):
    model_config = ConfigDict(extra="ignore")
    timestamp: str = Field(min_length=10, max_length=40)
    asset_type: Literal["model", "battery", "transmitter"]
    asset_id: str = Field(min_length=1, max_length=64)
    rule_id: Optional[str] = Field(default=None, max_length=64)
    category: str = Field(default="General", max_length=60)
    summary: str = Field(min_length=1, max_length=300)
    flights_at_event: int = Field(default=0, ge=0, le=100000)
    notes: str = Field(default="", max_length=1000)


class AccountBackupBundle(BaseModel):
    model_config = ConfigDict(extra="ignore")
    transmitters: List[ImportTx] = Field(default_factory=list, max_length=200)
    batteries: List[ImportBattery] = Field(default_factory=list, max_length=500)
    models: List[ImportModel] = Field(default_factory=list, max_length=300)
    locations: List[ImportLocation] = Field(default_factory=list, max_length=100)
    logs: List[ImportLog] = Field(default_factory=list, max_length=10000)
    maintenance_rules: List[ImportMaintRule] = Field(default_factory=list, max_length=500)
    maintenance_logs: List[ImportMaintLog] = Field(default_factory=list, max_length=2000)
