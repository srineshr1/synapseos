"""Validated argv for user-session controls and the package helper."""
import re

from .mcp import tool_spec

ACTIONS = {
    "wifi": ["on", "off", "status"],
    "volume": ["up", "down", "set", "mute"],
    "brightness": ["up", "down", "set"],
}
SPECS = [
    tool_spec(name, ("Read or switch Wi-Fi." if name == "wifi" else
                     f"Control {name}. Set requires percent. Steps default to 5%."), {
        "action": {"type": "string", "enum": actions},
        **({} if name == "wifi" else {
            "percent": {"type": "integer", "minimum": 0, "maximum": 100},
        }),
    }, ["action"])
    for name, actions in ACTIONS.items()
] + [
    tool_spec("sleep", "Suspend the computer."),
    tool_spec("pkg_install", "Install named repository packages.", {
        "packages": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 32},
    }, ["packages"]),
]


def command(name, args):
    if name == "sleep":
        return "Suspend the computer", ["systemctl", "suspend"]
    if name == "pkg_install":
        packages = args.get("packages")
        if (not isinstance(packages, list) or not 1 <= len(packages) <= 32
                or any(not isinstance(p, str) or not re.fullmatch(
                    r"[a-z0-9@_+][a-z0-9@_.+-]{0,127}", p) for p in packages)):
            raise ValueError("Expected 1–32 repository package names")
        return "Install " + ", ".join(packages), [
            "/usr/bin/pkexec", "/usr/lib/synapseos/synapseos-system-helper", name, *packages,
        ]
    action = args.get("action")
    if action not in ACTIONS[name]:
        raise ValueError(f"Invalid {name} action")
    if name == "wifi":
        return f"Wi-Fi {action}", ["nmcli", "radio", "wifi"] + ([] if action == "status" else [action])
    if action == "mute":
        return "Mute audio", ["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1"]
    percent = args.get("percent", None if action == "set" else 5)
    if type(percent) is not int or not 0 <= percent <= 100:
        raise ValueError("Expected integer percent from 0 to 100")
    summary = f"{name.capitalize()} {action} {percent}%"
    value = f"{percent}%"
    if name == "volume":
        suffix = {"up": "+", "down": "-", "set": ""}[action]
        return summary, ["wpctl", "set-volume", "-l", "1", "@DEFAULT_AUDIO_SINK@", value + suffix]
    return summary, ["brightnessctl", "set", {"up": "+" + value, "down": value + "-", "set": value}[action]]
