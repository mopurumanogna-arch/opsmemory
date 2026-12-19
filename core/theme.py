"""Per-session blue-only light/dark theme system for OpsMemory.

Uses Streamlit session state + scoped CSS custom properties rather than
internal global config mutations (st._config.set_option), which would leak
across concurrent users on Streamlit Community Cloud.

STRICT PALETTE RULE: Blue and neutral cool-slate shades only.
Zero red, yellow, orange, or green UI colors anywhere.
"""

from __future__ import annotations

import html
from typing import Literal

import streamlit as st

ThemeMode = Literal["light", "dark"]

LIGHT_TOKENS: dict[str, str] = {
    "bg": "#F4F7FB",
    "surface": "#FFFFFF",
    "surface_alt": "#EAF0F8",
    "border": "#D2DDF0",
    "border_strong": "#9BB6E0",
    "text": "#0F1F38",
    "text_muted": "#4C6385",
    "accent": "#1D4ED8",
    "accent_hover": "#1E40AF",
    "accent_text": "#FFFFFF",
    "badge_strong_bg": "#DBEAFE",
    "badge_strong_fg": "#1E3A8A",
    "badge_strong_bd": "#1D4ED8",
    "badge_mid_bg": "#EFF6FF",
    "badge_mid_fg": "#1D4ED8",
    "badge_mid_bd": "#93C5FD",
    "badge_muted_bg": "#E6EDF7",
    "badge_muted_fg": "#3B5578",
    "badge_muted_bd": "#7E9AC2",
    "shadow": "0 1px 3px rgba(15, 31, 56, 0.06)",
}

DARK_TOKENS: dict[str, str] = {
    "bg": "#0B1220",
    "surface": "#111B2E",
    "surface_alt": "#17243D",
    "border": "#243654",
    "border_strong": "#3B5A8C",
    "text": "#E6EEF9",
    "text_muted": "#94A9C9",
    "accent": "#60A5FA",
    "accent_hover": "#93C5FD",
    "accent_text": "#081224",
    "badge_strong_bg": "#1E3A8A",
    "badge_strong_fg": "#DBEAFE",
    "badge_strong_bd": "#60A5FA",
    "badge_mid_bg": "#172A4D",
    "badge_mid_fg": "#93C5FD",
    "badge_mid_bd": "#3B82F6",
    "badge_muted_bg": "#152036",
    "badge_muted_fg": "#A9BDD8",
    "badge_muted_bd": "#4F6B94",
    "shadow": "0 1px 4px rgba(0, 0, 0, 0.28)",
}


def get_theme_mode() -> ThemeMode:
    mode = st.session_state.get("theme_mode", "light")
    return "dark" if mode == "dark" else "light"


def toggle_theme_mode() -> None:
    st.session_state["theme_mode"] = "dark" if get_theme_mode() == "light" else "light"


def get_tokens(mode: ThemeMode | None = None) -> dict[str, str]:
    active = mode or get_theme_mode()
    return DARK_TOKENS if active == "dark" else LIGHT_TOKENS


def inject_theme_css(mode: ThemeMode | None = None) -> None:
    """Inject calm, minimalist, strictly blue-only CSS for the active session."""
    t = get_tokens(mode)
    css = f"""
    <style>
        :root {{
            --om-bg: {t['bg']};
            --om-surface: {t['surface']};
            --om-surface-alt: {t['surface_alt']};
            --om-border: {t['border']};
            --om-border-strong: {t['border_strong']};
            --om-text: {t['text']};
            --om-text-muted: {t['text_muted']};
            --om-accent: {t['accent']};
            --om-accent-hover: {t['accent_hover']};
            --om-accent-text: {t['accent_text']};
            --om-badge-strong-bg: {t['badge_strong_bg']};
            --om-badge-strong-fg: {t['badge_strong_fg']};
            --om-badge-strong-bd: {t['badge_strong_bd']};
            --om-badge-mid-bg: {t['badge_mid_bg']};
            --om-badge-mid-fg: {t['badge_mid_fg']};
            --om-badge-mid-bd: {t['badge_mid_bd']};
            --om-badge-muted-bg: {t['badge_muted_bg']};
            --om-badge-muted-fg: {t['badge_muted_fg']};
            --om-badge-muted-bd: {t['badge_muted_bd']};
            --om-shadow: {t['shadow']};
        }}

        /* App background & typography */
        .stApp, [data-testid="stAppViewContainer"] {{
            background-color: var(--om-bg);
            color: var(--om-text);
        }}

        [data-testid="stHeader"] {{
            background-color: var(--om-bg);
        }}

        .block-container {{
            max-width: 980px;
            padding-top: 2rem;
            padding-bottom: 3rem;
        }}

        h1, h2, h3, h4, p, li, label, span, div {{
            color: var(--om-text);
        }}

        .stCaption, small, [data-testid="stCaptionContainer"] p {{
            color: var(--om-text-muted) !important;
        }}

        /* Sidebar */
        [data-testid="stSidebar"] {{
            background-color: var(--om-surface-alt);
            border-right: 1px solid var(--om-border);
        }}
        [data-testid="stSidebar"] hr {{
            border-color: var(--om-border);
            margin: 0.75rem 0;
        }}

        /* Primary & secondary buttons */
        .stButton > button[kind="primary"],
        .stFormSubmitButton > button[kind="primary"] {{
            background-color: var(--om-accent) !important;
            color: var(--om-accent-text) !important;
            border: 1px solid var(--om-accent) !important;
            border-radius: 8px;
            font-weight: 600;
            padding: 0.5rem 1.1rem;
            transition: background-color 0.15s ease;
        }}
        .stButton > button[kind="primary"] *,
        .stFormSubmitButton > button[kind="primary"] * {{
            color: var(--om-accent-text) !important;
        }}
        .stButton > button[kind="primary"]:hover,
        .stFormSubmitButton > button[kind="primary"]:hover {{
            background-color: var(--om-accent-hover) !important;
            border-color: var(--om-accent-hover) !important;
        }}

        .stButton > button[kind="secondary"],
        .stFormSubmitButton > button[kind="secondary"] {{
            background-color: var(--om-surface) !important;
            color: var(--om-text) !important;
            border: 1px solid var(--om-border-strong) !important;
            border-radius: 8px;
            font-weight: 500;
        }}
        .stButton > button[kind="secondary"]:hover,
        .stFormSubmitButton > button[kind="secondary"]:hover {{
            background-color: var(--om-surface-alt) !important;
            border-color: var(--om-accent) !important;
        }}

        /* Inputs, textareas, selects */
        .stTextInput input,
        .stTextArea textarea,
        [data-baseweb="select"] > div {{
            background-color: var(--om-surface) !important;
            color: var(--om-text) !important;
            border: 1px solid var(--om-border) !important;
            border-radius: 8px !important;
        }}
        .stTextInput input:focus,
        .stTextArea textarea:focus {{
            border-color: var(--om-accent) !important;
            box-shadow: 0 0 0 1px var(--om-accent) !important;
        }}
        [data-baseweb="popover"] ul,
        [data-baseweb="menu"] {{
            background-color: var(--om-surface) !important;
            color: var(--om-text) !important;
        }}

        /* File uploader & expander */
        [data-testid="stFileUploaderDropzone"] {{
            background-color: var(--om-surface) !important;
            border: 1px dashed var(--om-border-strong) !important;
            border-radius: 8px;
        }}
        [data-testid="stExpander"] {{
            background-color: var(--om-surface);
            border: 1px solid var(--om-border);
            border-radius: 10px;
        }}
        [data-testid="stExpander"] summary {{
            color: var(--om-text);
        }}

        /* Code blocks */
        pre, code {{
            background-color: var(--om-surface-alt) !important;
            color: var(--om-text) !important;
            border-color: var(--om-border) !important;
        }}

        /* Override Streamlit alerts to strictly blue-only shades */
        [data-testid="stAlert"],
        .stAlert > div {{
            background-color: var(--om-badge-mid-bg) !important;
            color: var(--om-text) !important;
            border: 1px solid var(--om-badge-mid-bd) !important;
            border-left: 4px solid var(--om-accent) !important;
            border-radius: 8px !important;
        }}
        [data-testid="stAlert"] p,
        [data-testid="stAlert"] div {{
            color: var(--om-text) !important;
        }}

        /* OpsMemory custom calm components */
        .om-brand {{
            font-size: 1.15rem;
            font-weight: 700;
            letter-spacing: -0.02em;
            color: var(--om-text);
            margin-bottom: 0.15rem;
        }}
        .om-brand-sub {{
            font-size: 0.78rem;
            color: var(--om-text-muted);
            margin-bottom: 0.75rem;
        }}
        .om-greeting {{
            font-size: 1.75rem;
            font-weight: 700;
            letter-spacing: -0.025em;
            color: var(--om-text);
            margin: 0 0 0.25rem 0;
        }}
        .om-subtitle {{
            font-size: 0.95rem;
            color: var(--om-text-muted);
            margin: 0 0 1.25rem 0;
        }}
        .om-section-title {{
            font-size: 0.95rem;
            font-weight: 600;
            letter-spacing: 0.01em;
            color: var(--om-text);
            margin: 1.5rem 0 0.6rem 0;
            padding-bottom: 0.4rem;
            border-bottom: 1px solid var(--om-border);
        }}
        .om-card {{
            background-color: var(--om-surface);
            border: 1px solid var(--om-border);
            border-radius: 10px;
            padding: 0.9rem 1.05rem;
            margin-bottom: 0.6rem;
            box-shadow: var(--om-shadow);
        }}
        .om-card-title {{
            font-size: 0.96rem;
            font-weight: 600;
            color: var(--om-text);
            margin: 0;
        }}
        .om-card-meta {{
            font-size: 0.82rem;
            color: var(--om-text-muted);
            margin-top: 0.25rem;
        }}
        .om-empty {{
            background-color: var(--om-surface);
            border: 1px dashed var(--om-border);
            border-radius: 10px;
            padding: 1rem 1.1rem;
            color: var(--om-text-muted);
            font-size: 0.88rem;
        }}
        .om-notice {{
            background-color: var(--om-badge-mid-bg);
            border: 1px solid var(--om-badge-mid-bd);
            border-left: 3px solid var(--om-accent);
            border-radius: 8px;
            padding: 0.7rem 0.9rem;
            font-size: 0.86rem;
            color: var(--om-text);
            margin: 0.5rem 0 0.9rem 0;
        }}
        .om-badge {{
            display: inline-block;
            font-size: 0.73rem;
            font-weight: 600;
            padding: 0.18rem 0.55rem;
            border-radius: 999px;
            letter-spacing: 0.01em;
            vertical-align: middle;
            margin-right: 0.3rem;
        }}
        .om-badge-strong {{
            background-color: var(--om-badge-strong-bg);
            color: var(--om-badge-strong-fg);
            border: 1px solid var(--om-badge-strong-bd);
        }}
        .om-badge-mid {{
            background-color: var(--om-badge-mid-bg);
            color: var(--om-badge-mid-fg);
            border: 1px solid var(--om-badge-mid-bd);
        }}
        .om-badge-muted {{
            background-color: var(--om-badge-muted-bg);
            color: var(--om-badge-muted-fg);
            border: 1px dashed var(--om-badge-muted-bd);
        }}
        .om-divider {{
            border: 0;
            border-top: 1px solid var(--om-border);
            margin: 1.25rem 0;
        }}
        /* Compact footer & hide Streamlit chrome clutter */
        #MainMenu {{ visibility: hidden; }}
        footer {{ visibility: hidden; }}
        hr {{ border-color: var(--om-border); }}
    </style>
    """
    st.markdown(css, unsafe_allow_html=True)


def badge_html(label: str, variant: Literal["strong", "mid", "muted"] = "mid") -> str:
    """Return escaped HTML for a strictly blue-only pill badge."""
    safe_label = html.escape(label)
    return f'<span class="om-badge om-badge-{variant}">{safe_label}</span>'


def status_badge_html(status: str) -> str:
    if status == "resolved":
        return badge_html("Resolved · Evidence-Supported", "strong")
    if status == "pending_verification":
        return badge_html("Pending Verification", "mid")
    if status == "investigating":
        return badge_html("Investigating", "mid")
    return badge_html("Open", "muted")


def severity_badge_html(severity: str) -> str:
    label = severity.capitalize()
    if severity == "critical":
        return badge_html(label, "strong")
    if severity == "high":
        return badge_html(label, "mid")
    return badge_html(label, "muted")
