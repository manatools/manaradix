"""Manaradix — About page.

Static information about the application: version, author, copyright,
and license.  Always present as the last tab, independent of the
system's snapshot state.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from manaradix import __version__
from manaradix.core.assets import about_logo_path, logo_path
from manaradix.i18n import _
from manaradix.ui.model import PageModel, Widget

if TYPE_CHECKING:
    from manaradix.module import AppContext

_AUTHOR = "Matteo Pasotti (xquiet)"
_EMAIL = "xquiet@coriolite.com"
_COPYRIGHT = "© 2026 Matteo Pasotti"
_LICENSE = "GPLv3+"
_WEBSITE = "https://github.com/manatools/manaradix"
_BUGS = "https://github.com/manatools/manaradix/issues"

_GPL_NOTICE = _(
    "Manaradix is free software: you can redistribute it and/or modify it "
    "under the terms of the GNU General Public License as published by the "
    "Free Software Foundation, either version 3 of the License, or (at your "
    "option) any later version."
)


class AboutPage:
    """Static about/information page (author, copyright, license)."""

    page_id = "about"
    title = _("About")

    def __init__(self, app_context) -> None:
        self.app = app_context

    def build_model(self):
        """Return a ``PageModel`` with the application information.

        2×2 row grid of uniform cells (every section fills its cell,
        so the four frames align and share the same size): identity
        next to the details, the license notice next to the resources,
        so the GPL text wraps at a readable half-width measure.  Plain-text URLs,
        no buttons: ``xdg-open`` would fail silently on ncurses and
        servers, and a typeable URL works everywhere.
        """
        # A pre-scaled raster (180px wide): every backend renders it at
        # the same modest size, with no scaling API required.  Falls
        # back to the full-size logo, then to no image at all (ncurses
        # shows a placeholder frame either way).
        icon = about_logo_path() or logo_path()

        identity_fields = []
        if icon:
            identity_fields.append(Widget.image(id="about_logo", path=icon))
        identity_fields.append(
            # Wrapped: identity must also read well on ncurses, where
            # the image renders as a plain placeholder.
            Widget.label(
                id="about_description",
                text=_(
                    "Btrfs snapshot, subvolume, and filesystem "
                    "management utility for Linux"
                ),
                wrap=True,
            ),
        )

        sections = [
            {
                "title": "Manaradix",
                "id": "identity",
                "fill": True,
                "fields": identity_fields,
            },
            {
                "title": _("Details"),
                "id": "details",
                "fill": True,
                "fields": [
                    Widget.label(
                        id="about_version",
                        text=_("Version: %s") % __version__,
                    ),
                    Widget.label(
                        id="about_author",
                        text=_("Author: %s") % _AUTHOR,
                    ),
                    Widget.label(
                        id="about_email",
                        text=_("Email: %s") % _EMAIL,
                    ),
                    Widget.label(id="about_copyright", text=_COPYRIGHT),
                ],
            },
            {
                "title": _("License"),
                "id": "license",
                "fill": True,
                "fields": [
                    Widget.label(
                        id="about_license",
                        text=_("GNU General Public License, version 3 "
                               "or later (GPLv3+)"),
                    ),
                    # Wrapped: the notice must not stretch the window width.
                    Widget.label(id="about_gpl", text=_GPL_NOTICE, wrap=True),
                ],
            },
            {
                "title": _("Resources"),
                "id": "resources",
                "fill": True,
                "fields": [
                    Widget.label(
                        id="about_website",
                        text=_("Website: %s") % _WEBSITE,
                    ),
                    Widget.label(
                        id="about_bugs",
                        text=_("Report bugs: %s") % _BUGS,
                    ),
                    Widget.label(
                        id="about_manual",
                        text=_("Manual: man manaradix"),
                    ),
                    Widget.label(
                        id="about_translators",
                        text=_("Translations by the Mageia community."),
                    ),
                ],
            },
        ]
        return PageModel(
            sections=sections,
            rows=[
                ["identity", "details"],
                ["license", "resources"],
            ],
        )
