"""One place that turns a name you say into 'what to open'. Order:

  1. a shortcut you made           ("remember colab as https://...")
  2. an installed app with exactly that name (Netflix, Claude, WhatsApp... from the Start menu / taskbar)
  3. a known website               (gmail, github, colab ...)
  4. an installed app that closely matches ('chrome' -> Google Chrome)
  5. an app Alfred has already seen you use

Say 'app' to force step 2 and 4/5, or 'in browser' to force steps 1 and 3.
"""
from __future__ import annotations

import difflib

from alfred.actions.web.sites import ALIASES, SITES
from alfred.exceptions import ActionBlocked, AlfredError


class OpenAnything:
    def __init__(self, web, shortcuts, installed, launcher, guard) -> None:
        self.web, self.shortcuts, self.installed, self.launcher, self.guard = web, shortcuts, installed, launcher, guard

    def _site_name(self, name: str) -> str | None:
        name = ALIASES.get(name, name)
        return name if name in SITES else None

    def _app(self, app) -> str:
        self.guard.check("app_launch", detail=f"{app.name} (user)")
        self.installed.launch(app)
        return f"Opened the {app.name} app."

    def open(self, name: str, prefer: str = "") -> str:
        name = name.strip().lower()
        if not name:
            raise AlfredError("Open what?")
        switch = getattr(self.guard, "kill_switch", None)
        if switch is not None and switch.engaged:        # the kill switch wins over any 'not found'
            raise ActionBlocked("Alfred is halted (kill switch engaged).")
        if name.startswith("my ") and not self.shortcuts.get(name):
            name = name[3:]                                  # 'my chrome' -> 'chrome', but a shortcut named 'my course' still works
        if prefer != "app":
            url = self.shortcuts.get(name)
            if url:
                return self.web.open_url(url, f"shortcut {name}").message
        if prefer != "web":
            exact = self.installed.exact(name)
            if exact:
                return self._app(exact)
        if prefer != "app":
            site = self._site_name(name)
            if site:
                return self.web.open_site(site).message
        if prefer != "web":
            close = self.installed.matches(name, limit=1)
            if close:
                return self._app(close[0])
            try:
                self.launcher.launch(name, "user")
                return f"Opened {name}."
            except ActionBlocked:
                pass
        raise AlfredError(self._not_found(name, prefer))

    def suggestions(self, name: str) -> list[str]:
        pool = (list(self.shortcuts.all()) + list(SITES) + list(ALIASES)
                + [a.name.lower() for a in self.installed.all()] + self.launcher.known_apps())
        return difflib.get_close_matches(name, pool, n=3, cutoff=0.75)

    def _not_found(self, name: str, prefer: str) -> str:
        hint = self.suggestions(name)
        msg = f"I could not find '{name}' as a shortcut, site or app on this laptop."
        if hint:
            msg += " Did you mean: " + ", ".join(hint) + "?"
        return msg + " Say `apps` to see what I can open, or `remember " + name + " as https://...` to add a site."

    def listing(self) -> str:
        apps = [a.name for a in self.installed.all()]
        mine = self.shortcuts.all()
        lines = ["Sites: " + ", ".join(sorted(SITES))]
        if mine:
            lines.append("Your shortcuts: " + ", ".join(f"{k}" for k in sorted(mine)))
        lines.append("Installed apps: " + (", ".join(apps[:60]) + (" ..." if len(apps) > 60 else "") if apps
                                          else "(none found; this works on Windows)"))
        seen = self.launcher.known_apps()
        if seen:
            lines.append("Apps I have seen you use: " + ", ".join(seen))
        return "\n".join(lines)

