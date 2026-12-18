"""Profiles: apply a set of hardware settings in one press."""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from .. import __app_name__
from ..fwtool import PRIORITY_WRITE, Result
from ..profiles import DEFAULTS, Profile, ProfileStore
from .base import Page

FP_LEVELS = ["", "auto", "high", "medium", "low", "ultra-low"]
FAN_MODES = ["", "auto", "duty"]


class ProfilesPage(Page):
    title = "Profiles"
    subtitle = "Named sets of settings, applied in one press"

    def build(self) -> None:
        self.store = ProfileStore.load(self.app.settings.get("profiles"))

        intro = self.stacked_card("How these work")
        ttk.Label(
            intro.content,
            text=(
                "A profile only changes the settings it names. Leaving a field blank means the "
                "profile does not touch it, so a travel profile will not quietly reset your "
                "keyboard backlight. Fan settings are applied last, so if an earlier step fails "
                "the machine is left on automatic fan control."
            ),
            style="Muted.TLabel",
            wraplength=580,
            justify="left",
        ).pack(anchor="w")

        self.list_card = self.stacked_card("Your profiles")
        self.list_frame = ttk.Frame(self.list_card.content, style="Card.TFrame")
        self.list_frame.pack(fill="x")

        actions = ttk.Frame(self.list_card.content, style="Card.TFrame")
        actions.pack(fill="x", pady=(14, 0))
        ttk.Button(actions, text="New profile", command=lambda: self._edit(None)).pack(side="left")
        ttk.Button(actions, text="Restore built-ins", command=self._restore_defaults).pack(
            side="left", padx=8
        )
        self.status = ttk.Label(self.list_card.content, text="", style="Muted.TLabel", wraplength=580)
        self.status.pack(anchor="w", pady=(12, 0))

        self._render()

    # -- rendering

    def _render(self) -> None:
        for child in self.list_frame.winfo_children():
            child.destroy()

        if not self.store.profiles:
            ttk.Label(self.list_frame, text="No profiles yet.", style="Muted.TLabel").pack(anchor="w")
            return

        for profile in self.store.profiles:
            row = ttk.Frame(self.list_frame, style="Card.TFrame")
            row.pack(fill="x", pady=(0, 10))

            text = ttk.Frame(row, style="Card.TFrame")
            text.pack(side="left", fill="x", expand=True)
            ttk.Label(text, text=profile.name, style="Value.TLabel").pack(anchor="w")
            ttk.Label(text, text=profile.summary(), style="Muted.TLabel").pack(anchor="w")
            if profile.description:
                ttk.Label(
                    text, text=profile.description, style="Muted.TLabel", wraplength=420
                ).pack(anchor="w")

            ttk.Button(row, text="Edit", command=lambda p=profile: self._edit(p)).pack(
                side="right", padx=(8, 0)
            )
            if not profile.builtin:
                ttk.Button(row, text="Delete", command=lambda p=profile: self._delete(p)).pack(
                    side="right", padx=(8, 0)
                )
            ttk.Button(
                row, text="Apply", style="Accent.TButton", command=lambda p=profile: self._apply(p)
            ).pack(side="right")

    def _save(self) -> None:
        self.app.settings.set("profiles", self.store.dump())
        self.app.settings.save()

    # -- actions

    def _apply(self, profile: Profile) -> None:
        steps = profile.commands()
        if not steps:
            self.status.configure(text=f"{profile.name} has no settings to apply.")
            return

        unsupported = [
            desc for args, desc in steps if not self.supports(args[0].lstrip("-"))
        ]
        if unsupported:
            self.status.configure(
                text=f"This build of framework_tool cannot set: {', '.join(unsupported)}."
            )
            return

        if not self.app.confirm_write(f"Apply the {profile.name} profile?\n\n{profile.summary()}"):
            return

        self.status.configure(text=f"Applying {profile.name}...")
        self._run_steps(profile.name, list(steps), [])

    def _run_steps(self, name: str, remaining: list, done: list[str]) -> None:
        """Run each command in turn, stopping at the first failure.

        Sequential rather than fired all at once so a failure part way through
        is reported against the step that caused it.
        """
        if not remaining:
            self.status.configure(text=f"{name} applied: {', '.join(done)}.")
            self.app.settings.set("active_profile", name)
            self.app.settings.save()
            return

        args, description = remaining[0]

        def finished(result: Result) -> None:
            if not result.ok:
                self.status.configure(
                    text=f"{name} stopped at {description}: {self.app.explain_failure(result)}"
                )
                return
            done.append(description)
            self._run_steps(name, remaining[1:], done)

        if args[0] == "--autofanctrl":
            # Through the controller so a running fan curve is stopped rather
            # than left to fight the profile.
            controller = self.app.fan_curve
            if controller.running or controller.curve_owns_fans:
                controller.user_restore_auto()
                done.append(description)
                self._run_steps(name, remaining[1:], done)
                return
            controller.manual(args, finished)
        elif args[0] in ("--fansetduty", "--fansetrpm"):
            self.app.fan_curve.manual(args, finished)
        else:
            self.submit(f"profile:{name}:{description}", args, finished, priority=PRIORITY_WRITE)

    def _delete(self, profile: Profile) -> None:
        if not messagebox.askokcancel(
            __app_name__, f"Delete the {profile.name} profile?", parent=self
        ):
            return
        self.store.remove(profile.name)
        self._save()
        self._render()

    def _restore_defaults(self) -> None:
        for default in DEFAULTS:
            self.store.upsert(Profile(**default.to_dict()))
        self._save()
        self._render()
        self.status.configure(text="Built-in profiles restored.")

    def _edit(self, profile: Profile | None) -> None:
        ProfileEditor(self, profile, self._on_saved)

    def _on_saved(self, profile: Profile, original_name: str | None) -> None:
        if original_name and original_name != profile.name:
            self.store.remove(original_name)
        self.store.upsert(profile)
        self._save()
        self._render()
        self.status.configure(text=f"{profile.name} saved.")


class ProfileEditor(tk.Toplevel):
    """Modal editor. Blank means 'do not change this setting'."""

    def __init__(self, parent: ProfilesPage, profile: Profile | None, on_save) -> None:
        super().__init__(parent)
        self.transient(parent.winfo_toplevel())
        self.title("New profile" if profile is None else f"Edit {profile.name}")
        self.resizable(False, False)
        self.configure(bg=parent.palette.surface)

        self.on_save = on_save
        self.original_name = profile.name if profile else None
        self.profile = profile

        body = ttk.Frame(self, style="Card.TFrame", padding=20)
        body.pack(fill="both", expand=True)
        body.columnconfigure(1, weight=1)

        ttk.Label(
            body,
            text="Leave a field blank to leave that setting untouched.",
            style="Muted.TLabel",
            wraplength=380,
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 14))

        self.name = self._entry(body, 1, "Name", profile.name if profile else "")
        self.charge = self._entry(
            body, 2, "Charge limit %", str(profile.charge_limit) if profile and profile.charge_limit is not None else ""
        )
        self.kblight = self._entry(
            body, 3, "Keyboard backlight %", str(profile.kblight) if profile and profile.kblight is not None else ""
        )

        ttk.Label(body, text="Power button LED", style="Key.TLabel").grid(row=4, column=0, sticky="w", pady=5)
        self.fp = ttk.Combobox(body, values=FP_LEVELS, state="readonly", width=16)
        self.fp.set(profile.fp_led_level if profile and profile.fp_led_level else "")
        self.fp.grid(row=4, column=1, sticky="w", pady=5)

        ttk.Label(body, text="Fans", style="Key.TLabel").grid(row=5, column=0, sticky="w", pady=5)
        self.fan_mode = ttk.Combobox(body, values=FAN_MODES, state="readonly", width=16)
        self.fan_mode.set(profile.fan_mode if profile and profile.fan_mode else "")
        self.fan_mode.grid(row=5, column=1, sticky="w", pady=5)

        self.fan_duty = self._entry(
            body, 6, "Fan duty %", str(profile.fan_duty) if profile and profile.fan_duty is not None else ""
        )
        self.description = self._entry(body, 7, "Note", profile.description if profile else "")

        self.error = ttk.Label(body, text="", style="Danger.TLabel", wraplength=380)
        self.error.grid(row=8, column=0, columnspan=2, sticky="w", pady=(10, 0))

        buttons = ttk.Frame(body, style="Card.TFrame")
        buttons.grid(row=9, column=0, columnspan=2, sticky="e", pady=(16, 0))
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="right", padx=(8, 0))
        ttk.Button(buttons, text="Save", style="Accent.TButton", command=self._save).pack(side="right")

        self.name.focus_set()
        self.grab_set()

    def _entry(self, parent, row: int, label: str, value: str) -> ttk.Entry:
        ttk.Label(parent, text=label, style="Key.TLabel").grid(row=row, column=0, sticky="w", pady=5, padx=(0, 14))
        entry = ttk.Entry(parent, width=24)
        entry.insert(0, value)
        entry.grid(row=row, column=1, sticky="ew", pady=5)
        return entry

    def _optional_int(self, entry: ttk.Entry, label: str, low: int, high: int) -> int | None:
        raw = entry.get().strip()
        if not raw:
            return None
        if not raw.isdigit() or not low <= int(raw) <= high:
            raise ValueError(f"{label} must be a whole number between {low} and {high}.")
        return int(raw)

    def _save(self) -> None:
        name = self.name.get().strip()
        if not name:
            self.error.configure(text="A profile needs a name.")
            return
        try:
            charge = self._optional_int(self.charge, "Charge limit", 20, 100)
            kblight = self._optional_int(self.kblight, "Keyboard backlight", 0, 100)
            duty = self._optional_int(self.fan_duty, "Fan duty", 0, 100)
        except ValueError as exc:
            self.error.configure(text=str(exc))
            return

        mode = self.fan_mode.get() or None
        if mode == "duty" and duty is None:
            self.error.configure(text="Pinning the fans needs a duty percentage.")
            return

        self.on_save(
            Profile(
                name=name,
                charge_limit=charge,
                kblight=kblight,
                fp_led_level=self.fp.get() or None,
                fan_mode=mode,
                fan_duty=duty,
                description=self.description.get().strip(),
                builtin=bool(self.profile and self.profile.builtin),
            ),
            self.original_name,
        )
        self.destroy()
