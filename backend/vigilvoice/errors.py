class ApiError(Exception):
    def __init__(self, status: int, detail: str, **extra: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail
        self.extra = extra


UNAVAILABLE = "The service is unavailable. Try again."
FAILED = "Something went wrong. Try again."
NOT_AUDIO = "This file is not a WAV, MP3, M4A or OGG recording."
TOO_LARGE = "This file is over 500 MB. Split it and upload the parts."
REQUEST_TOO_LARGE = "This request is too large."
NO_KEY = "Send an Idempotency-Key header holding a UUID."
KEY_REUSED = "This Idempotency-Key was already used for a different upload."
SAME_AUDIO = "This recording is already uploaded. Confirm only if it is a separate call."
NO_AUTHORITY = "Enter the order that permits analysing this recording."
NO_DECLARATION = "Confirm that this is not a call with a lawyer."
