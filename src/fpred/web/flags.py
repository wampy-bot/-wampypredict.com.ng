"""Country flags for the leagues, drawn here as tiny inline pictures (simplified: Portugal's
coat of arms is a small dot). Nothing is fetched from anywhere."""

from __future__ import annotations

from markupsafe import Markup

# league code -> country
COUNTRY: dict[str, str] = {
    "E0": "England", "E1": "England", "SP1": "Spain", "I1": "Italy", "D1": "Germany",
    "F1": "France", "N1": "Netherlands", "P1": "Portugal",
}

_SHAPES: dict[str, str] = {
    "England": '<rect width="30" height="20" fill="#ffffff"/><rect x="13" width="4" height="20" '
               'fill="#ce1124"/><rect y="8" width="30" height="4" fill="#ce1124"/>',
    "Spain": '<rect width="30" height="20" fill="#c60b1e"/><rect y="5" width="30" height="10" '
             'fill="#ffc400"/>',
    "Italy": '<rect width="10" height="20" fill="#008c45"/><rect x="10" width="10" height="20" '
             'fill="#f4f5f0"/><rect x="20" width="10" height="20" fill="#cd212a"/>',
    "Germany": '<rect width="30" height="7" fill="#000000"/><rect y="7" width="30" height="6" '
               'fill="#dd0000"/><rect y="13" width="30" height="7" fill="#ffce00"/>',
    "France": '<rect width="10" height="20" fill="#002395"/><rect x="10" width="10" height="20" '
              'fill="#ffffff"/><rect x="20" width="10" height="20" fill="#ed2939"/>',
    "Netherlands": '<rect width="30" height="7" fill="#ae1c28"/><rect y="7" width="30" '
                   'height="6" fill="#ffffff"/><rect y="13" width="30" height="7" '
                   'fill="#21468b"/>',
    "Portugal": '<rect width="12" height="20" fill="#006600"/><rect x="12" width="18" '
                'height="20" fill="#ff0000"/><circle cx="12" cy="10" r="3.5" fill="#ffcc00"/>',
}


def flag(competition: str) -> Markup:
    """The league's country flag as an inline picture (empty for a league without one)."""
    country = COUNTRY.get(competition)
    if country is None:
        return Markup("")
    return Markup('<svg class="flag" viewBox="0 0 30 20" role="img" aria-label="%s">%s</svg>'
                  % (country, _SHAPES[country]))
