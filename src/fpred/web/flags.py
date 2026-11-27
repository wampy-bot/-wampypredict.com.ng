"""Country flags for the leagues, drawn here as tiny inline pictures (simplified: Portugal's
coat of arms is a small dot, Turkey's crescent and star and Greece's stripes are drawn plainly).
Nothing is fetched from anywhere."""

from __future__ import annotations

from markupsafe import Markup

# league code -> country
COUNTRY: dict[str, str] = {
    "E0": "England", "E1": "England", "SP1": "Spain", "I1": "Italy", "D1": "Germany",
    "F1": "France", "N1": "Netherlands", "P1": "Portugal", "B1": "Belgium", "T1": "Turkey",
    "G1": "Greece", "SC0": "Scotland",
    "E2": "England", "E3": "England", "EC": "England", "D2": "Germany", "I2": "Italy",
    "SP2": "Spain", "F2": "France", "SC1": "Scotland", "SC2": "Scotland", "SC3": "Scotland",
}

_GREECE_STRIPES = "".join(
    f'<rect y="{n * 20 / 9:.3f}" width="30" height="{20 / 9:.3f}" fill="#ffffff"/>'
    for n in (1, 3, 5, 7))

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
    "Belgium": '<rect width="10" height="20" fill="#000000"/><rect x="10" width="10" height="20" '
               'fill="#fdda24"/><rect x="20" width="10" height="20" fill="#ef3340"/>',
    "Turkey": '<rect width="30" height="20" fill="#e30a17"/><circle cx="11" cy="10" r="5" '
              'fill="#ffffff"/><circle cx="12.3" cy="10" r="4" fill="#e30a17"/>'
              '<polygon points="17,10 19.6,9.1 19.6,6.4 21.2,8.6 23.8,7.8 22.2,10 23.8,12.2 '
              '21.2,11.4 19.6,13.6 19.6,10.9" fill="#ffffff"/>',
    "Greece": '<rect width="30" height="20" fill="#0d5eaf"/>' + _GREECE_STRIPES
              + '<rect width="11.111" height="11.111" fill="#0d5eaf"/>'
              '<rect x="4.444" width="2.222" height="11.111" fill="#ffffff"/>'
              '<rect y="4.444" width="11.111" height="2.222" fill="#ffffff"/>',
    "Scotland": '<rect width="30" height="20" fill="#005eb8"/><path d="M0 0L30 20M30 0L0 20" '
                'stroke="#ffffff" stroke-width="3.6"/>',
}


def flag(competition: str) -> Markup:
    """The league's country flag as an inline picture (empty for a league without one)."""
    country = COUNTRY.get(competition)
    if country is None:
        return Markup("")
    return Markup('<svg class="flag" viewBox="0 0 30 20" role="img" aria-label="%s">%s</svg>'
                  % (country, _SHAPES[country]))
