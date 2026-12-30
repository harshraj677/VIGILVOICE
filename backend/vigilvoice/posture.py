"""Which security controls are on in this running service, for officers and operators.

`on` is said only of what this process can see working. What it cannot see, such as the
certificate on the proxy, is `unknown`. No value of a setting is given, only its state.
This is not a certificate, and does not show that the system may be used for real calls.
"""

from typing import Literal

from pydantic import BaseModel

from .config import Settings

State = Literal["on", "off", "warning", "unknown"]


class Control(BaseModel):
    name: str
    state: State
    detail: str


def controls(cfg: Settings, encrypting: bool, register: bool | None = None,
             audit_reader: bool | None = None) -> list[Control]:
    """`encrypting`: a key was loaded. `register`: whether the table of monitoring orders is
    in the database; None if nobody looked."""
    production = cfg.app_env != "development"

    def say(name: str, state: State, detail: str) -> Control:
        return Control(name=name, state=state, detail=detail)

    found = [
        say("Officer sign-in", "warning" if cfg.dev_auth else "on",
            "Development sign-in is on. It trusts any staff number." if cfg.dev_auth
            else "Password and session. Accounts lock after failures."),
        say("Second factor", "off", "Not built."),
        say("Secure session cookie", "on" if production else "warning",
            "Sent only over HTTPS." if production
            else "Development mode also sends it over plain HTTP."),
        say("HTTPS", "unknown" if cfg.dashboard_origin.startswith("https://") else "off",
            "Set up on the proxy, which this service cannot check."
            if cfg.dashboard_origin.startswith("https://")
            else "The dashboard's address is not HTTPS."),
        say("Recordings encrypted", "warning" if encrypting else "off",
            "New recordings are. A live call's file is encrypted when the call ends, and "
            "older recordings stay as they are." if encrypting
            else "Recordings are stored without encryption by this service."),
        say("Sound of live calls kept", "warning" if cfg.live_recording_enabled else "off",
            "Every monitored call is recorded to disk (LIVE_RECORDING_ENABLED)."
            if cfg.live_recording_enabled else "Only the transcript of a live call is kept."),
        say("API documentation closed", "on" if not (cfg.dev_auth or cfg.api_docs)
            else "warning", "The list of routes is not served."
            if not (cfg.dev_auth or cfg.api_docs) else "The list of routes is open to anyone."),
        say("Rule for classifying contacts", "warning" if cfg.contact_policy_ref.strip() else "off",
            "A reference is set. This service cannot check that it was approved."
            if cfg.contact_policy_ref.strip() else "None is set. " + (
                "Monitored calls are refused." if production
                else "Production would refuse monitored calls.")),
        say("Automatic deletion", "off", "Not built. Old recordings are deleted only by an "
            "approved command." if cfg.retention_deletion_enabled
            else "Nothing is deleted by age."),
    ]
    if register is not None:
        found.append(say("Monitoring orders can be revoked", "on" if register else "off",
                         "Each order is checked against the register." if register
                         else "An order is only a text that an officer types. It is not checked."))
    if audit_reader is not None:
        found.append(say("Audit log viewer", "on" if audit_reader else "off",
                         "Auditors can read this prison's entries." if audit_reader
                         else "It needs a database change that is not applied yet."))
    return found
