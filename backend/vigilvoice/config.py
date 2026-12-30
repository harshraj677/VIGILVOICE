from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import BeforeValidator, Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

MB = 1024 * 1024


def _upper(value: Any) -> Any:
    return value.strip().upper() if isinstance(value, str) else value


Provider = Annotated[Literal["GEMINI", "SARVAM"], BeforeValidator(_upper)]
ProviderOrNone = Annotated[Literal["GEMINI", "SARVAM", ""], BeforeValidator(_upper)]


class Settings(BaseSettings):
    """Values come from the environment or backend/.env."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # PROPOSED: a private local directory until the team chooses an audio store.
    audio_storage_path: Path = Path("var/audio")
    # Encrypts new recordings. Make one with: python -m vigilvoice.recording_crypto new-key PATH
    recording_key_file: str = ""  # empty: recordings are NOT encrypted by this service
    database_url: str = ""  # API, as vigilvoice_api
    worker_database_url: str = ""  # worker, as vigilvoice_worker
    migration_database_url: str = ""  # Alembic and setup, as the owner
    test_database_url: str = ""  # tests create and drop their own database
    # Temporary file job queue.
    state_path: Path = Path("var/state")
    redis_url: str = ""  # empty: use the temporary file queue
    max_upload_bytes: int = 500 * MB
    disk_warn_percent: float = 80.0
    disk_stop_percent: float = 95.0
    # PROPOSED. Attempts and audio sent are counted in the database.
    transcription_max_attempts: int = Field(default=5, ge=1, le=10)
    transcription_retry_s: float = Field(default=30, gt=0)
    transcription_timeout_s: float = Field(default=600, gt=0)
    transcription_lease_s: float = Field(default=900, gt=0)
    daily_audio_minutes: float = Field(default=120, ge=0)  # sent in any 24 hours; 0 sends nothing
    # Live monitoring. The secret needs 32 characters or more.
    livekit_url: str = ""
    livekit_api_key: str = ""
    livekit_api_secret: SecretStr = SecretStr("")
    live_max_minutes: float = Field(default=30, gt=0, le=240)
    live_chunk_ms: int = Field(default=250, ge=100, le=10_000)  # captions wait for a chunk
    dashboard_origin: str = ""  # the only browser origin allowed, for CORS and WebSockets
    # PROPOSED, all untried on real devices and networks. Seconds.
    worker_heartbeat_s: float = Field(default=2, gt=0)
    worker_stale_s: float = Field(default=10, gt=0)  # then its calls are ended
    watchdog_s: float = Field(default=2, gt=0)
    # Calls one live worker captures at a time; 0: no limit. With 1 and a worker for each call,
    # a worker that dies ends one call. A call that no worker has room for ends by itself.
    live_max_calls: int = Field(default=0, ge=0, le=100)
    # false: no sound of a live call is written to disk, only its transcript. Nobody can then
    # check a line by ear, and what was not transcribed cannot be recovered.
    live_recording_enabled: bool = True
    capture_start_s: float = Field(default=15, gt=0)  # from the notice to audio being received
    audio_warn_s: float = Field(default=3, gt=0)  # a party without audio: unmonitored
    audio_timeout_s: float = Field(default=15, gt=0)  # then the call is ended
    party_left_s: float = Field(default=20, gt=0)  # to come back; then the call is ended
    ws_ticket_s: float = Field(default=30, gt=0, le=60)
    ws_max_minutes: float = Field(default=15, gt=0, le=60)  # then sign in again
    # Who transcribes and who analyses (providers.py, docs/AI_PROVIDERS.md). Empty: AI_PROVIDER.
    ai_provider: Provider = "GEMINI"
    transcription_provider: ProviderOrNone = ""
    detection_provider: ProviderOrNone = ""
    # Asked when the first one fails. Empty: nobody. Calls may then go to both companies.
    ai_fallback_provider: ProviderOrNone = ""
    # Sarvam AI. Used only where it is chosen above. Synthetic or acted audio only.
    sarvam_api_key: SecretStr = SecretStr("")
    sarvam_stt_model: str = "saaras:v4"  # live and recorded; tried 29 Dec 2026
    sarvam_llm_model: str = "sarvam-105b"  # tried 29 Dec 2026
    sarvam_live_enabled: bool = True
    sarvam_file_enabled: bool = True
    # verbatim: words as spoken, for evidence. codemix writes English words in Latin letters.
    sarvam_stt_mode: Literal["verbatim", "transcribe", "codemix"] = "verbatim"
    # fast: the first interim words soonest. simulated gives no interim words at all.
    sarvam_stream_type: Literal["fast", "balanced", "simulated"] = "fast"
    sarvam_llm_max_tokens: int = Field(default=12_000, ge=1000, le=64_000)
    # Live speech-to-text. Off unless both are set. A free-tier key lets Google use
    # the audio to improve its products: synthetic or acted audio only.
    gemini_api_key: SecretStr = SecretStr("")
    gemini_live_enabled: bool = False
    gemini_live_model: str = "gemini-transcribe-live-1"  # stable, checked 29 Dec 2026
    live_language_codes: str = ""  # BCP-47 hints, by comma. Empty: automatic
    # PROPOSED, untried with real speech.
    live_daily_audio_minutes: float = Field(default=120, ge=0)  # sent in 24 hours, all calls
    live_session_max_s: float = Field(default=540, gt=10, le=590)  # Google's limit is 600
    live_replay_ms: int = Field(default=15_000, ge=0, le=60_000)
    live_stall_s: float = Field(default=20, gt=0)
    live_cooldown_s: float = Field(default=15, gt=0)
    live_rate_limit_s: float = Field(default=30, gt=0)
    live_auth_block_s: float = Field(default=600, gt=0)
    live_max_streams: int = Field(default=50, ge=1, le=200)  # sessions per side per call
    # Module 3, threat detection (docs/THREAT_DETECTION.md). PROPOSED values.
    detection_enabled: bool = False  # and the key of the provider chosen
    # Stable, checked 29 Dec 2026, and the one tried for real. gemini-3.8-flash allows
    # 20 requests a day on the free tier and timed out when tried: see THREAT_DETECTION.md.
    detection_model: str = "gemini-3.5-flash-lite"
    # Findings below this raise no alert, but are kept with the call. Distress and an officer's
    # own code words always raise one.
    alert_min_severity: Literal["info", "low", "medium", "high", "critical"] = "low"
    code_words_file: str = ""  # JSON, {"words": "what they mean here"}: hints for the model
    detection_timeout_s: float = Field(default=60, gt=0, le=600)
    detection_live_timeout_s: float = Field(default=30, gt=0, le=600)  # then a newer window
    detection_live_lanes: int = Field(default=2, ge=1, le=8)  # live requests at the same time
    detection_window_lines: int = Field(default=40, ge=5, le=200)  # live: the latest lines
    detection_full_lines: int = Field(default=1500, ge=50, le=5000)  # whole call: per request
    detection_debounce_s: float = Field(default=5, ge=0)  # live: at most one window this often
    detection_merge_s: float = Field(default=60, ge=0)  # same category this close: one finding
    detection_max_attempts: int = Field(default=3, ge=1, le=10)
    detection_retry_s: float = Field(default=30, gt=0)
    detection_lease_s: float = Field(default=180, gt=0)
    detection_daily_requests: int = Field(default=500, ge=0)  # all prisons, 24 hours
    # Reports in Kannada and Hindi (docs/REPORT_LANGUAGES.md), by the detection worker. PROPOSED values.
    translation_enabled: bool = True  # has no effect without detection
    translation_model: str = ""  # empty: the same as detection_model, and so the same quota
    translation_daily_requests: int = Field(default=60, ge=0)  # all prisons, 24 hours
    translation_timeout_s: float = Field(default=60, gt=0, le=600)
    translation_max_chars: int = Field(default=12_000, ge=1000)  # of the originals, per request
    translation_max_attempts: int = Field(default=3, ge=1, le=10)
    # How the voice sounds (docs/VOICE_EMOTION.md), by a model on this machine: no audio leaves it.
    emotion_enabled: bool = False
    emotion_model_path: Path = Path("var/models/emotion2vec_plus_large")
    emotion_threads: int = Field(default=4, ge=1, le=64)
    emotion_max_attempts: int = Field(default=3, ge=1, le=10)
    emotion_lease_s: float = Field(default=600, gt=0)  # renewed while a long call is read
    ffmpeg_path: str = "ffmpeg"
    ffmpeg_timeout_s: float = 1800.0
    # Recorded files: gemini-transcribe-1, off unless set and GEMINI_API_KEY is given.
    gemini_file_enabled: bool = False
    gemini_file_model: str = "gemini-transcribe-1"  # stable; called for real 29 Dec 2026
    file_language_codes: str = ""  # BCP-47 hints, by comma. Empty: automatic
    # Longest part, overlap included. 4-minute parts worked on 29 Dec 2026; 5.5, 7 and
    # 14 minutes were refused (503) every time. See vigilvoice/gemini_file.py (G24).
    split_seconds: float = Field(default=235, gt=20)
    overlap_seconds: float = 5.0
    app_env: Literal["development", "production"] = "production"
    # Officer sign-in (POST /v1/auth/login). PROPOSED values; no second factor yet.
    session_idle_minutes: float = Field(default=15, gt=0, le=120)
    session_hours: float = Field(default=12, gt=0, le=24)
    login_max_failures: int = Field(default=5, ge=1, le=20)  # then the account is locked
    login_lock_minutes: float = Field(default=15, gt=0)
    # Failures from one network address, over all accounts, in the same number of minutes.
    login_address_failures: int = Field(default=20, ge=1, le=1000)
    trusted_proxies: str = ""  # addresses by comma, whose X-Real-IP is believed
    # /docs, /redoc and /openapi.json. Refused in production; development sign-in has them on.
    api_docs: bool = False
    # The approved rule for classifying contacts as privileged. A monitored call in
    # production is refused without it. See authorization.py.
    contact_policy_ref: str = ""
    # Retention (retention.py). No period is set: the law and the department decide them.
    # Without a period nothing of that kind is ever due. Days.
    retention_audio_days: int | None = Field(default=None, ge=1)
    retention_transcript_days: int | None = Field(default=None, ge=1)
    retention_finding_days: int | None = Field(default=None, ge=1)
    retention_backup_days: int | None = Field(default=None, ge=1)
    retention_policy_ref: str = ""  # the approval of those periods
    retention_deletion_enabled: bool = False  # and an approved command: nothing runs by itself
    retention_holds_path: str = ""  # call IDs that must be kept, one on each line
    backup_path: Path = Path("var/backups")
    # Also accepts the x-dev-officer header, which trusts any staff number. NOT
    # authentication. Needs app_env=development and a request made on this machine.
    dev_auth: bool = False
    # Outside the database. Put it where the database administrator cannot write.
    audit_checkpoint_path: Path = Path("var/audit-checkpoints.jsonl")
