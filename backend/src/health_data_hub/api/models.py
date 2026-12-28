from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator, model_validator


class ApiModel(BaseModel):
    model_config = ConfigDict(extra="ignore")


class HealthResponse(ApiModel):
    status: str
    database: str


class ImportSummary(ApiModel):
    id: int
    source_size: int | None
    imported_at: datetime
    export_date: str | None
    status: str
    counts: dict[str, int] | None


class RecordTypeSummary(ApiModel):
    type: str
    type_short: str
    record_kind: str
    record_count: int
    days_recorded: int
    first_record: str | None
    latest_record: str | None


class HealthRecord(ApiModel):
    id: int
    type: str
    type_short: str
    record_kind: str
    source_name: str | None
    source_version: str | None
    device_name: str | None
    device_model: str | None
    device_hardware: str | None
    unit: str | None
    creation_date: str | None
    start_date: str | None
    end_date: str | None
    start_ts: int | None
    end_ts: int | None
    local_date: date | None
    timezone_offset_minutes: int | None
    value: str | None
    value_numeric: float | None
    value_short: str | None
    metadata: dict[str, Any] | None


class HealthRecordPage(ApiModel):
    items: list[HealthRecord]
    next_cursor: str | None


class WorkoutSummary(ApiModel):
    workout_id: int
    activity_type: str | None
    activity_identifier: str | None
    activity_label: str
    start_date: str | None
    end_date: str | None
    start_ts: int | None
    end_ts: int | None
    local_date: date | None
    timezone_offset_minutes: int | None
    source_name: str | None
    source_version: str | None
    duration: float | None
    duration_unit: str | None
    distance: float | None
    distance_unit: str | None
    active_energy: float | None
    active_energy_unit: str | None
    average_heart_rate: float | None
    maximum_heart_rate: float | None
    heart_rate_unit: str | None


class WorkoutPage(ApiModel):
    items: list[WorkoutSummary]
    next_cursor: str | None


class WorkoutStatistic(ApiModel):
    type: str | None
    type_short: str | None
    start_date: str | None
    end_date: str | None
    average: float | None
    minimum: float | None
    maximum: float | None
    sum: float | None
    most_recent: float | None
    unit: str | None


class WorkoutDetail(WorkoutSummary):
    statistics: list[WorkoutStatistic]


class WorkoutTypeSummary(ApiModel):
    activity_type: str | None
    activity_label: str
    workout_count: int


class FirstFiveK(ApiModel):
    distance_m: Literal[5000] = 5000
    elapsed_seconds: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    time_basis: Literal["elapsed"] = "elapsed"
    method: Literal["distance_samples"] = "distance_samples"
    estimated: Literal[True] = True


class FirstTenK(ApiModel):
    distance_m: Literal[10000] = 10000
    elapsed_seconds: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    time_basis: Literal["elapsed"] = "elapsed"
    method: Literal["distance_samples"] = "distance_samples"
    estimated: Literal[True] = True


class RunningWorkout(ApiModel):
    workout_id: int
    start_date: str | None
    local_date: date | None
    duration: float | None
    duration_unit: str | None
    distance: float | None
    distance_unit: str | None
    active_energy: float | None
    active_energy_unit: str | None
    average_heart_rate: float | None
    maximum_heart_rate: float | None
    average_running_speed: float | None
    running_speed_unit: str | None
    average_running_power: float | None
    minimum_running_power: float | None
    maximum_running_power: float | None
    running_power_unit: str | None
    average_cadence: float | None
    cadence_unit: str | None
    average_stride_length: float | None
    stride_length_unit: str | None
    average_ground_contact_time: float | None
    ground_contact_time_unit: str | None
    average_vertical_oscillation: float | None
    vertical_oscillation_unit: str | None
    weather_temperature: float | None
    weather_temperature_unit: str | None
    weather_temperature_source: str | None
    weather_humidity: float | None
    weather_humidity_unit: str | None
    weather_humidity_source: str | None
    weather_apparent_temperature: float | None
    weather_apparent_temperature_unit: str | None
    weather_apparent_temperature_source: str | None
    weather_wind_speed: float | None
    weather_wind_speed_unit: str | None
    weather_wind_speed_source: str | None
    weather_wind_direction: float | None
    weather_wind_direction_unit: str | None
    weather_wind_direction_source: str | None
    weather_wind_gusts: float | None
    weather_wind_gusts_unit: str | None
    weather_wind_gusts_source: str | None
    weather_precipitation: float | None
    weather_precipitation_unit: str | None
    weather_precipitation_source: str | None
    weather_code: int | None
    weather_code_source: str | None
    weather_provider: str | None
    weather_timestamp: datetime | None
    weather_workout_summary: dict[str, Any] = Field(default_factory=dict)
    first_5k: FirstFiveK | None = None
    first_10k: FirstTenK | None = None


class ActivityDay(ApiModel):
    date: date
    active_energy_burned: float | None
    active_energy_burned_goal: float | None
    active_energy_burned_unit: str | None
    apple_exercise_time: float | None
    apple_exercise_time_goal: float | None
    apple_stand_hours: float | None
    apple_stand_hours_goal: float | None


SyncText = Annotated[str, Field(min_length=1, max_length=255)]
SyncNumber = Annotated[float, Field(allow_inf_nan=False)]


class StrictApiModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class WorkoutStatisticInput(StrictApiModel):
    type: SyncText
    start_date: AwareDatetime | None = None
    end_date: AwareDatetime | None = None
    average: SyncNumber | None = None
    minimum: SyncNumber | None = None
    maximum: SyncNumber | None = None
    sum: SyncNumber | None = None
    most_recent: SyncNumber | None = None
    unit: Annotated[str, Field(min_length=1, max_length=64)] | None = None

    @model_validator(mode="after")
    def validate_statistic(self) -> Self:
        if self.start_date and self.end_date and self.end_date < self.start_date:
            raise ValueError("statistic end_date cannot be earlier than start_date")
        values = (self.average, self.minimum, self.maximum, self.sum, self.most_recent)
        if all(value is None for value in values):
            raise ValueError("a statistic must contain at least one numeric value")
        return self


class WorkoutRouteLocationInput(StrictApiModel):
    latitude: Annotated[float, Field(ge=-90, le=90, allow_inf_nan=False)]
    longitude: Annotated[float, Field(ge=-180, le=180, allow_inf_nan=False)]
    recorded_at: AwareDatetime | None = None


class WorkoutSyncInput(StrictApiModel):
    healthkit_uuid: UUID
    activity_type: SyncText
    start_date: AwareDatetime
    end_date: AwareDatetime
    duration_seconds: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    source: dict[str, Any]
    device: dict[str, Any]
    metadata: dict[str, Any]
    statistics: Annotated[list[WorkoutStatisticInput], Field(max_length=100)]
    route_location: WorkoutRouteLocationInput | None = None

    @model_validator(mode="after")
    def validate_dates(self) -> Self:
        if self.end_date < self.start_date:
            raise ValueError("end_date cannot be earlier than start_date")
        statistics = [statistic.model_dump_json() for statistic in self.statistics]
        if len(statistics) != len(set(statistics)):
            raise ValueError("statistics contains duplicate values")
        return self


class WorkoutSyncBatch(StrictApiModel):
    batch_id: UUID
    device_id: UUID
    workouts: Annotated[list[WorkoutSyncInput], Field(max_length=50)] = Field(
        default_factory=list
    )
    deleted_uuids: Annotated[list[UUID], Field(max_length=50)] = Field(default_factory=list)

    @field_validator("workouts")
    @classmethod
    def unique_workout_uuids(cls, workouts: list[WorkoutSyncInput]) -> list[WorkoutSyncInput]:
        identifiers = [workout.healthkit_uuid for workout in workouts]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("workouts contains duplicate healthkit_uuid values")
        return workouts

    @field_validator("deleted_uuids")
    @classmethod
    def unique_deleted_uuids(cls, identifiers: list[UUID]) -> list[UUID]:
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("deleted_uuids contains duplicate values")
        return identifiers

    @model_validator(mode="after")
    def validate_batch(self) -> Self:
        uploaded = {workout.healthkit_uuid for workout in self.workouts}
        if uploaded.intersection(self.deleted_uuids):
            raise ValueError("a HealthKit UUID cannot be uploaded and deleted in one batch")
        if not self.workouts and not self.deleted_uuids:
            raise ValueError("a sync batch cannot be empty")
        return self


class WorkoutSyncAcknowledgement(StrictApiModel):
    batch_id: UUID
    status: str
    inserted: int
    updated: int
    unchanged: int
    deleted: int
    # Persistence-layer details used only to decide whether to emit the
    # post-commit analytics notification. These are deliberately excluded from
    # the stable iOS acknowledgement contract.
    running_inserted: int = Field(default=0, exclude=True, repr=False)
    running_updated: int = Field(default=0, exclude=True, repr=False)
    running_deleted: int = Field(default=0, exclude=True, repr=False)
    running_weather_workout_ids: tuple[int, ...] = Field(default=(), exclude=True, repr=False)


__all__ = [
    "ActivityDay",
    "HealthRecord",
    "HealthRecordPage",
    "HealthResponse",
    "ImportSummary",
    "RecordTypeSummary",
    "RunningWorkout",
    "WorkoutDetail",
    "WorkoutPage",
    "WorkoutRouteLocationInput",
    "WorkoutStatistic",
    "WorkoutStatisticInput",
    "WorkoutSummary",
    "WorkoutSyncAcknowledgement",
    "WorkoutSyncBatch",
    "WorkoutSyncInput",
    "WorkoutTypeSummary",
]
