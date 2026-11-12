from __future__ import annotations

import csv
import io
import json
import os
import uuid
from datetime import datetime
from decimal import Decimal
from html import escape

import httpx
import streamlit as st
from PIL import Image, ImageDraw

API_URL = os.getenv("API_URL", "http://localhost:8000").rstrip("/")
NAV = [
    ("▦", "Dashboard"),
    ("▤", "Inventario"),
    ("▣", "Productos"),
    ("▧", "Facturas"),
    ("♙", "Proveedores"),
    ("♧", "Clientes"),
    ("⇧", "Compras"),
    ("⇩", "Ventas"),
    ("↔", "Movimientos de inventario"),
    ("▥", "Reportes y estadísticas"),
    ("⚙", "Usuarios y permisos"),
    ("☷", "Configuración"),
]

st.set_page_config(page_title="StockFlow", page_icon="📦", layout="wide")
st.markdown(
    """
    <style>
    :root {
      --navy:#0b1f3a; --navy-soft:#142d4d; --blue:#2563eb; --blue-light:#edf4ff;
      --bg:#f5f7fb; --surface:#fff; --ink:#172b4d; --muted:#718096;
      --line:#e7edf5; --green:#16845b; --amber:#a96b00; --red:#c43d45;
    }
    html, body, [class*="css"] {
      font-family:Inter,"Segoe UI",Arial,sans-serif; color:var(--ink);
      -webkit-font-smoothing:antialiased;
    }
    *, *:before, *:after { box-sizing:border-box; }
    html, body, .stApp, [data-testid="stAppViewContainer"], [data-testid="stMain"] {
      min-width:0; width:100%; max-width:100%;
    }
    .stApp {
      background:radial-gradient(ellipse at 86% 0%,#eaf1ff 0,transparent 30%),var(--bg);
    }
    [data-testid="stHeader"] { background:rgba(244,247,251,.9); }
    [data-testid="stMain"] > div {
      width:100%; max-width:1480px; margin:0 auto;
      padding:clamp(1rem, 2.2vw, 1.8rem) clamp(1rem, 3vw, 2.5rem) 3rem;
    }
    [data-testid="stSidebar"] {
      background:linear-gradient(180deg,#0b1f3a 0%,#102746 100%); border-right:0;
      box-shadow:8px 0 30px #1027460a;
    }
    [data-testid="stSidebar"] > div:first-child { padding:1.35rem .85rem; }
    [data-testid="stSidebar"] * { color:#dce7f7; }
    [data-testid="stSidebar"] [data-testid="stMarkdownContainer"] h1 { color:white; }
    [data-testid="stSidebar"] [role="radiogroup"] { gap:.35rem; }
    [data-testid="stSidebar"] [role="radiogroup"] label {
      min-height:42px; padding:.42rem .65rem; margin:0; border:1px solid transparent;
      border-radius:10px; transition:background .16s ease,color .16s ease,border-color .16s ease;
    }
    [data-testid="stSidebar"] [role="radiogroup"] label:hover {
      background:#ffffff0d; border-color:#ffffff12;
    }
    [data-testid="stSidebar"] [role="radiogroup"] label:has(input:checked) {
      background:linear-gradient(110deg,#2563eb,#3478f6); color:white;
      border-color:#ffffff20; box-shadow:0 5px 16px #2563eb40;
    }
    [data-testid="stSidebar"] [role="radiogroup"] label p {
      font-size:.87rem; font-weight:550; letter-spacing:.005em;
    }
    [data-testid="stSidebar"] button {
      border:1px solid #ffffff24; border-radius:9px; background:#ffffff08;
    }
    [data-testid="stSidebar"] button:hover {
      border-color:#ffffff55; background:#ffffff12;
    }
    [data-testid="stSidebar"] hr { border-color:#ffffff20; }
    [data-testid="stSidebar"] [data-testid="stCaptionContainer"] {
      color:#aebfd5; font-size:.78rem;
    }
    .brand { display:flex; gap:10px; align-items:center; padding:7px 5px 22px; color:white;
      font-size:20px; font-weight:750; letter-spacing:-.02em; }
    .brand-mark { width:36px; height:36px; display:grid; place-items:center; border-radius:11px;
      background:linear-gradient(145deg,#3478f6,#1554c0); color:white; font-size:18px;
      box-shadow:0 6px 16px #1677f255; }
    .page-heading {
      position:relative; padding:0 0 1.2rem; margin-bottom:1.35rem;
      border-bottom:1px solid var(--line);
    }
    .eyebrow { color:var(--blue); font-size:11px; font-weight:700; text-transform:uppercase;
      letter-spacing:.12em; margin-bottom:7px; }
    .page-title {
      color:var(--ink); font-size:30px; line-height:1.18; font-weight:750;
      letter-spacing:-.035em; margin:0;
    }
    .page-subtitle { color:var(--muted); font-size:14px; margin-top:7px; }
    .top-profile { display:flex; align-items:center; justify-content:flex-end; gap:10px;
      color:var(--ink); padding:.3rem .1rem 1rem; font-size:13px; }
    .avatar { display:grid; place-items:center; width:34px; height:34px; border-radius:50%;
      color:#1458b8; background:var(--blue-light); border:1px solid #dce9ff; font-weight:700; }
    .profile-name { font-weight:650; }
    .profile-role { color:var(--muted); font-size:11px; margin-top:1px; }
    div[data-testid="stMetric"] {
      min-height:116px; position:relative; overflow:hidden; background:var(--surface);
      border:1px solid var(--line); border-radius:15px; padding:18px 19px;
      box-shadow:0 4px 16px #13294b08; transition:transform .16s ease,box-shadow .16s ease;
    }
    div[data-testid="stMetric"]:before {
      content:""; position:absolute; inset:0 0 auto; height:3px;
      background:linear-gradient(90deg,#2563eb,#7db4ff);
    }
    div[data-testid="stMetric"]:hover {
      transform:translateY(-2px); box-shadow:0 10px 24px #13294b12;
    }
    div[data-testid="stMetricLabel"] { color:var(--muted); font-size:12px; font-weight:600; }
    div[data-testid="stMetricValue"] {
      color:var(--ink); font-size:25px; font-weight:750; letter-spacing:-.025em;
    }
    div[data-testid="stMetricDelta"] { font-size:11px; }
    h2, h3 { color:var(--ink); letter-spacing:-.025em; }
    h2 { font-size:20px !important; font-weight:700 !important; }
    h3 { font-size:16px !important; font-weight:680 !important; }
    [data-testid="stVerticalBlockBorderWrapper"] {
      background:var(--surface); border:1px solid var(--line); border-radius:15px;
      padding:1rem 1.1rem; box-shadow:0 4px 16px #13294b08;
    }
    div[data-testid="stDataFrame"] {
      background:var(--surface); border:1px solid var(--line); border-radius:12px;
      max-width:100%; min-width:0; overflow:auto; touch-action:pan-x pan-y;
      -webkit-overflow-scrolling:touch; box-shadow:0 3px 12px #13294b08;
    }
    div[data-testid="stForm"] {
      background:var(--surface); border:1px solid var(--line); padding:22px;
      border-radius:15px; box-shadow:0 4px 16px #13294b08;
    }
    div[data-testid="stTextInput"] input, div[data-testid="stNumberInput"] input,
    div[data-testid="stTextArea"] textarea,
    div[data-testid="stSelectbox"] [data-baseweb="select"] > div {
      background:#fff; border-color:#dbe3ee; border-radius:9px;
      transition:border-color .15s,box-shadow .15s; }
    div[data-testid="stTextInput"] input:focus, div[data-testid="stNumberInput"] input:focus,
    div[data-testid="stTextArea"] textarea:focus {
      border-color:var(--blue); box-shadow:0 0 0 3px #2563eb1a;
    }
    div.stButton > button, .stFormSubmitButton > button,
    div[data-testid="stDownloadButton"] button {
      min-height:40px; border-radius:9px; font-weight:650; transition:all .15s ease; }
    div.stButton > button[kind="primary"], .stFormSubmitButton > button[kind="primary"] {
      background:linear-gradient(110deg,#2563eb,#3478f6); border-color:#2563eb;
      box-shadow:0 3px 8px #2563eb24; }
    div.stButton > button[kind="primary"]:hover,
    .stFormSubmitButton > button[kind="primary"]:hover {
      background:#1d56d8; border-color:#1d56d8; box-shadow:0 5px 14px #1677f233; }
    [data-testid="stTabs"] button { font-weight:600; }
    [data-testid="stTabs"] button[aria-selected="true"] { color:var(--blue); }
    [data-testid="stAlert"] {
      border-radius:12px; box-shadow:0 4px 14px #13294b0a;
    }
    [data-testid="stAlert"] [data-testid="stMarkdownContainer"] p {
      margin:0; font-size:.9rem; font-weight:550; line-height:1.5;
      overflow-wrap:anywhere;
    }
    [data-testid="stExpander"] {
      border:1px solid var(--line); border-radius:12px; background:white;
      box-shadow:0 2px 8px #13294b06;
    }
    body:has(.login-brand), body:has(.login-brand) .stApp {
      background:radial-gradient(ellipse at 50% 0%,#1b2a40 0%,#0b1320 70%);
    }
    body:has(.login-brand) [data-testid="stHeader"],
    body:has(.login-brand) [data-testid="stMain"] > div { background:transparent; }
    body:has(.login-brand) [data-testid="stMain"] > div {
      max-width:1080px; min-height:100vh; display:flex; flex-direction:column;
      justify-content:center; padding:2.5rem;
    }
    body:has(.login-brand) [data-testid="stElementContainer"][data-stale="true"] {
      visibility:hidden;
    }
    body:has(.login-brand) [data-testid="stHorizontalBlock"]:has(.login-brand) {
      gap:0 !important; overflow:hidden; border:1px solid #2a3749;
      border-radius:16px; background:#131e2d; box-shadow:0 30px 80px #02081770;
    }
    body:has(.login-brand) [data-testid="stHorizontalBlock"]:has(.login-brand)
      > [data-testid="stColumn"] { padding:0; }
    body:has(.login-brand) [data-testid="stColumn"]:has(.login-brand) {
      background:linear-gradient(150deg,#101c2c 0%,#0c1624 100%);
    }
    body:has(.login-brand) [data-testid="stColumn"]:has(.login-form-marker) {
      padding:3.7rem 4.7rem !important; background:#131e2d;
    }
    body:has(.login-brand) [data-testid="stColumn"]:has(.login-form-marker)
      > div[data-testid="stVerticalBlock"] {
      width:100%; max-width:370px; margin:0 auto;
    }
    .login-brand { min-height:590px; height:100%; box-sizing:border-box; overflow:hidden;
      position:relative; padding:48px 50px; color:white; display:flex; flex-direction:column; }
    .login-brand:before { content:""; position:absolute; inset:auto -20% -35% 20%;
      height:70%; background:radial-gradient(ellipse at 55% 40%,#174b7a30,transparent 65%);
      pointer-events:none; }
    .login-brand:after { content:""; position:absolute; width:430px; height:430px;
      right:-295px; bottom:-290px; border:1px solid #ffffff0d; border-radius:50%;
      box-shadow:0 0 0 58px #ffffff03,0 0 0 116px #ffffff02; }
    .login-brand .brand { position:relative; z-index:1; gap:12px; padding:0;
      font-size:26px; letter-spacing:-.035em; }
    .login-logo { width:42px; height:42px; flex:none; }
    .login-brand .brand-flow { color:#2787ed; }
    .login-brand .brand-copy { margin-top:68px; position:relative; z-index:1; }
    .login-kicker { color:#5f9ddd; font-size:10px; font-weight:700;
      letter-spacing:.16em; margin-bottom:14px; }
    .login-brand h2 { color:#f1f5fa !important; font-size:32px !important; line-height:1.22;
      font-weight:620 !important; letter-spacing:-.04em; margin-bottom:14px; }
    .login-brand .brand-copy > p { max-width:330px; color:#9eacc0; font-size:14px;
      line-height:1.7; margin:0; }
    .login-cube { position:absolute; z-index:1; width:260px; height:260px;
      right:22px; bottom:38px; opacity:.72; }
    .login-brand-foot { position:absolute; z-index:1; left:50px; bottom:46px;
      color:#72839a; font-size:9px; font-weight:600; letter-spacing:.15em; }
    .login-form-marker { height:0; }
    .login-heading { color:#f2f5fa; font-size:29px; line-height:1.2; font-weight:650;
      letter-spacing:-.035em; margin:.2rem 0 .45rem; }
    .login-heading span { color:#2787ed; }
    .login-caption { color:#9ba9bc; font-size:14px; margin-bottom:1.8rem; }
    body:has(.login-brand) div[data-testid="stForm"] {
      background:transparent; border:0; padding:0; border-radius:0; box-shadow:none;
    }
    body:has(.login-brand) div[data-testid="stTextInput"] label {
      color:#c6d0df; font-size:12px; font-weight:550;
    }
    body:has(.login-brand) div[data-testid="stTextInput"] input {
      min-height:43px; color:#edf3fb; background:#101a28; border:1px solid #354256;
      border-radius:7px;
    }
    body:has(.login-brand) div[data-testid="stTextInput"] input::placeholder { color:#77879d; }
    body:has(.login-brand) div[data-testid="stTextInput"] input:focus {
      border-color:#3188ed; box-shadow:0 0 0 3px #3188ed20;
    }
    body:has(.login-brand) [data-testid="stFormSubmitButton"] button {
      min-height:48px; margin-top:.55rem; color:white; border:1px solid #2780e5;
      border-radius:7px; background:#1676df; box-shadow:0 5px 16px #0675f926;
    }
    body:has(.login-brand) [data-testid="stFormSubmitButton"] button:hover {
      background:#2486ef; border-color:#2486ef;
    }
    body:has(.login-brand) [data-testid="stFormSubmitButton"] button:focus-visible {
      outline:3px solid #7db4ff; outline-offset:3px;
    }
    body:has(.login-brand) div.stButton > button:not([kind="primary"]) {
      min-height:34px; padding:.25rem .4rem; color:#9eb5d1; border:1px solid transparent;
      background:transparent; border-radius:6px; font-size:12px; font-weight:500;
      text-align:left;
    }
    body:has(.login-brand) div.stButton > button:not([kind="primary"]):hover {
      border-color:transparent; background:#1b2a3d; color:#dce9f8;
    }
    body:has(.login-brand) [data-testid="stCaptionContainer"] { color:#91a0b5; }
    body:has(.login-brand) h2 { color:#f2f5fa !important; }
    body:has(.login-brand) [data-testid="stAlert"] {
      border:1px solid #59343e; border-radius:11px; background:#211b28;
      color:#f4cbd0; box-shadow:0 8px 24px #00000024;
    }
    body:has(.login-brand) [data-testid="stAlert"] [data-testid="stMarkdownContainer"] {
      color:#f4cbd0;
    }
    .login-divider { display:flex; align-items:center; gap:12px; color:#6f8097;
      font-size:9px; letter-spacing:.1em; margin:18px 0 8px; }
    .login-divider:before, .login-divider:after { content:""; flex:1; height:1px;
      background:#2b394d; }
    :focus-visible { outline:3px solid #7db4ff !important; outline-offset:2px; }
    @media (min-width: 761px) and (max-width: 1024px) {
      [data-testid="stMain"] > div { padding:1.25rem 1.35rem 2.5rem; }
      div[data-testid="stMetric"] { padding:16px; }
      body:has(.login-brand) [data-testid="stMain"] > div { padding:1.5rem; }
      body:has(.login-brand) [data-testid="stColumn"]:has(.login-form-marker) {
        padding:2.5rem 2rem !important;
      }
      .login-brand { min-height:540px; padding:38px; }
    }
    @media (max-width: 760px) {
      [data-testid="stMain"] > div {
        width:100%; max-width:100%; padding:1rem .8rem max(2rem, env(safe-area-inset-bottom));
        overflow-x:hidden;
      }
      [data-testid="stHorizontalBlock"] {
        display:grid !important; grid-template-columns:minmax(0, 1fr) !important;
        flex-wrap:wrap !important; align-items:stretch !important; gap:.65rem !important;
      }
      [data-testid="stHorizontalBlock"] > [data-testid="stColumn"] {
        min-width:0 !important; max-width:100% !important; width:auto !important;
        flex:none !important; margin-left:0 !important;
      }
      [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [data-testid="stMetric"])
        {
        grid-template-columns:repeat(2, minmax(0, 1fr)) !important;
      }
      [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [data-testid="stMetric"])
        > [data-testid="stColumn"] {
        min-width:0 !important; max-width:100% !important;
        width:auto !important; flex:none !important;
      }
      .page-heading { padding-bottom:1rem; margin-bottom:1rem; }
      .page-title { font-size:25px; overflow-wrap:anywhere; }
      .page-subtitle { font-size:13px; }
      .top-profile { justify-content:flex-start; padding:.25rem 0 .75rem; }
      div[data-testid="stMetric"] { min-height:92px; padding:13px 12px; }
      div[data-testid="stMetricValue"] {
        font-size:clamp(1rem, 5vw, 1.3rem); overflow-wrap:anywhere;
      }
      div[data-testid="stMetricLabel"] { font-size:11px; }
      div[data-testid="stForm"] { padding:15px; }
      div[data-testid="stTextInput"] input, div[data-testid="stNumberInput"] input,
      div[data-testid="stTextArea"] textarea,
      div[data-testid="stSelectbox"] [data-baseweb="select"] > div { font-size:16px; }
      div[data-testid="stTextInput"] input, div[data-testid="stNumberInput"] input,
      div[data-testid="stTextArea"] textarea,
      div[data-testid="stSelectbox"] [data-baseweb="select"] > div { min-height:44px; }
      div.stButton > button, .stFormSubmitButton > button,
      div[data-testid="stDownloadButton"] button { min-height:44px; }
      body:has(.login-brand) div.stButton > button {
        min-height:48px; touch-action:manipulation; position:relative; z-index:2;
      }
      div.stButton > button, .stFormSubmitButton > button,
      div[data-testid="stDownloadButton"] button {
        width:100%; max-width:100%; white-space:normal; overflow-wrap:anywhere;
      }
      div[data-testid="stDataFrame"] { width:100%; max-width:100%; overflow-x:auto; }
      [data-testid="stTabs"] { max-width:100%; }
      [data-testid="stTabs"] [role="tablist"] {
        max-width:100%; overflow-x:auto; scrollbar-width:thin;
      }
      body:has(.login-brand) [data-testid="stMain"] > div {
        min-height:100vh; min-height:100dvh; justify-content:flex-start;
        padding:max(.5rem, env(safe-area-inset-top)) .65rem
          max(1.25rem, env(safe-area-inset-bottom));
      }
      body:has(.login-brand) [data-testid="stMain"] { align-items:stretch; }
      body:has(.login-brand) [data-testid="stMainBlockContainer"] {
        width:100%; max-width:100%; overflow:visible;
      }
      body:has(.login-brand) [data-testid="stHorizontalBlock"]:has(.login-brand) {
        flex-direction:column; border-radius:14px;
      }
      body:has(.login-brand) [data-testid="stColumn"]:has(.login-form-marker) {
        padding:1.5rem 1.25rem 1.4rem !important;
      }
      body:has(.login-brand) [data-testid="stColumn"]:has(.login-form-marker)
        > div[data-testid="stVerticalBlock"] { max-width:440px; }
      .login-brand { min-height:270px; padding:23px; }
      .login-brand .brand { font-size:23px; }
      .login-logo { width:34px; height:34px; }
      .login-brand .brand-copy { margin-top:20px; }
      .login-brand h2 { font-size:23px !important; margin-bottom:7px; }
      .login-brand .brand-copy > p { max-width:260px; font-size:13px; }
      .login-cube { width:112px; height:112px; right:3px; bottom:8px; }
      .login-brand-foot { left:23px; bottom:19px; font-size:7px; }
      .login-heading { font-size:25px; }
      div[data-testid="stMetric"] { min-height:100px; padding:13px; }
      div[data-testid="stMetricValue"] { font-size:21px; }
      div[data-testid="stForm"] { padding:16px; }
    }
    @media (max-width: 380px) {
      [data-testid="stMain"] > div { padding-right:.6rem; padding-left:.6rem; }
      [data-testid="stHorizontalBlock"] { gap:.5rem !important; }
      [data-testid="stHorizontalBlock"]:has(> [data-testid="stColumn"] [data-testid="stMetric"])
        {
        grid-template-columns:repeat(2, minmax(0, 1fr)) !important;
      }
      .page-title { font-size:22px; }
      div[data-testid="stMetric"] { padding:11px 9px; }
      div[data-testid="stMetricValue"] { font-size:19px; }
      .login-brand { min-height:250px; padding:20px; }
      .login-brand-foot { left:20px; }
      .login-cube { width:90px; height:90px; }
      body:has(.login-brand) [data-testid="stColumn"]:has(.login-form-marker) {
        padding:1.25rem 1rem !important;
      }
    }
    @media (hover:none) {
      div[data-testid="stMetric"]:hover { transform:none; }
      div.stButton > button, .stFormSubmitButton > button { transition:none; }
    }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_resource
def api_client() -> httpx.Client:
    return httpx.Client(timeout=httpx.Timeout(8.0, connect=2.0))


def api(method: str, path: str, **kwargs):
    headers = kwargs.pop("headers", {})
    token = st.session_state.get("token")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        response = api_client().request(
            method,
            f"{API_URL}{path}",
            headers=headers,
            **kwargs,
        )
    except httpx.HTTPError:
        st.error("No se pudo conectar con el servidor. Verifica que esté disponible.")
        return None
    if response.is_error:
        st.error(api_error_message(response), icon=":material/error:")
        return None
    if response.status_code == 204 or not response.content:
        return {}
    return response.json()


def api_error_message(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        payload = None

    detail = payload.get("detail") if isinstance(payload, dict) else None
    if isinstance(detail, str) and detail.strip():
        return detail.strip()
    if isinstance(detail, list):
        messages = [
            item["msg"].strip()
            for item in detail
            if isinstance(item, dict)
            and isinstance(item.get("msg"), str)
            and item["msg"].strip()
        ]
        if messages:
            return " ".join(messages)
    return "No se pudo completar la solicitud. Intenta de nuevo."


def api_binary(path: str) -> bytes | None:
    headers = {}
    token = st.session_state.get("token")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        response = api_client().get(f"{API_URL}{path}", headers=headers)
    except httpx.HTTPError:
        st.error("No se pudo conectar con el servidor. Verifica que esté disponible.")
        return None
    if response.is_error:
        st.error(api_error_message(response), icon=":material/error:")
        return None
    return response.content


def set_login_action(action: str) -> None:
    st.session_state.login_action = action
    st.query_params["access"] = action


def required_label(label: str) -> str:
    return f"{label} *"


def required_fields_note() -> None:
    st.caption("El asterisco (*) indica un campo obligatorio.")


def role_label(role: str) -> str:
    return {"ADMIN_TOTAL": "Administrador total", "EMPLEADO": "Empleado"}.get(role, role)


def login_view():
    left, right = st.columns([0.95, 1.05], gap="small", vertical_alignment="center")
    with left:
        st.markdown(
            """
            <section class="login-brand">
              <div class="brand">
                <svg class="login-logo" viewBox="0 0 64 64" aria-hidden="true">
                  <path fill="#1685ff" d="M32 3 59 18.5 32 34 5 18.5 32 3Z"/>
                  <path fill="#0877ed" d="M5 23 29 37v26L5 49V23Z"/>
                  <path fill="#2494ff" d="M59 23 35 37v26l24-14V23Z"/>
                </svg>
                <span>Stock<span class="brand-flow">Flow</span></span>
              </div>
              <div class="brand-copy">
                <div class="login-kicker">GESTIÓN INTELIGENTE</div>
                <h2>Todo tu inventario,<br>bajo control.</h2>
                <p>Una forma más clara de gestionar productos, existencias y operaciones.</p>
              </div>
              <svg class="login-cube" viewBox="0 0 260 260" fill="none" aria-hidden="true">
                <path d="m130 28 93 53v105l-93 53-93-53V81l93-53Z"
                  fill="url(#cube-fill)" stroke="#4b8ac4" stroke-opacity=".48"/>
                <path d="m37 81 93 53 93-53M130 134v105" stroke="#76a9d8"
                  stroke-opacity=".52"/>
                <path d="m83 55 94 54v53l-47 27-93-54V81l46-26Z"
                  stroke="#76a9d8" stroke-opacity=".22"/>
                <path d="M83 55v54l47 25m47-80v55l-47 25"
                  stroke="#76a9d8" stroke-opacity=".35"/>
                <defs>
                  <linearGradient id="cube-fill" x1="43" y1="50" x2="221" y2="230"
                    gradientUnits="userSpaceOnUse">
                    <stop stop-color="#297bc0" stop-opacity=".18"/>
                    <stop offset="1" stop-color="#122b46" stop-opacity=".04"/>
                  </linearGradient>
                </defs>
              </svg>
              <div class="login-brand-foot">STOCKFLOW &nbsp;·&nbsp; INVENTARIO Y OPERACIONES</div>
            </section>
            """,
            unsafe_allow_html=True,
        )
    with right:
        st.markdown(
            "<div class='login-form-marker'></div>"
            "<div class='login-heading'>Bienvenido a<br><span>StockFlow</span></div>",
            unsafe_allow_html=True,
        )
        reset_token = st.query_params.get("reset_token")
        if reset_token:
            st.markdown(
                "<div class='login-caption'>Restablece tu contraseña</div>",
                unsafe_allow_html=True,
            )
            st.caption("Elige una contraseña nueva de al menos 10 caracteres.")
            with st.form("password-reset-confirm"):
                required_fields_note()
                new_password = st.text_input(required_label("Nueva contraseña"), type="password")
                confirmation = st.text_input(
                    required_label("Confirma la contraseña"), type="password"
                )
                submitted = st.form_submit_button(
                    "Guardar contraseña nueva", type="primary", width="stretch"
                )
            if submitted:
                if len(new_password) < 10:
                    st.warning("La contraseña debe tener al menos 10 caracteres.")
                elif new_password != confirmation:
                    st.warning("Las contraseñas no coinciden.")
                else:
                    result = api(
                        "POST",
                        "/auth/password-reset/confirm",
                        json={"token": reset_token, "password": new_password},
                    )
                    if result:
                        st.success(result["message"])
                        st.query_params.clear()
                        st.rerun()
            if st.button("Volver al inicio de sesión"):
                st.query_params.clear()
                st.rerun()
        else:
            valid_actions = {"login", "register", "status", "recovery"}
            action = st.query_params.get(
                "access", st.session_state.get("login_action", "login")
            )
            if action not in valid_actions:
                action = "login"
            st.session_state.login_action = action
            if action == "login":
                st.markdown(
                    "<div class='login-caption'>Inicia sesión para continuar</div>",
                    unsafe_allow_html=True,
                )
                with st.form("login"):
                    required_fields_note()
                    email = st.text_input(
                        required_label("Correo electrónico"), placeholder="tu@empresa.com"
                    )
                    password = st.text_input(
                        required_label("Contraseña"),
                        type="password",
                        placeholder="Tu contraseña",
                    )
                    submitted = st.form_submit_button(
                        "Iniciar sesión", type="primary", width="stretch"
                    )
                if submitted:
                    result = api("POST", "/auth/login", json={"email": email, "password": password})
                    if result:
                        st.session_state.token = result["access_token"]
                        st.session_state.user = result["user"]
                        st.rerun()
                st.markdown(
                    "<div class='login-divider'>OTRAS OPCIONES</div>",
                    unsafe_allow_html=True,
                )
                account_col, status_col = st.columns(2)
                account_col.button(
                    "Solicitar una cuenta",
                    width="stretch",
                    key="login-request-account",
                    on_click=set_login_action,
                    args=("register",),
                )
                status_col.button(
                    "Estado de cuenta",
                    width="stretch",
                    key="login-account-status",
                    on_click=set_login_action,
                    args=("status",),
                )
                st.button(
                    "Olvidé mi contraseña",
                    width="stretch",
                    key="login-password-recovery",
                    on_click=set_login_action,
                    args=("recovery",),
                )
            elif action == "register":
                st.markdown(
                    "<div class='login-caption'>Solicita acceso a StockFlow</div>",
                    unsafe_allow_html=True,
                )
                with st.form("register"):
                    required_fields_note()
                    name = st.text_input(required_label("Nombre completo"))
                    email = st.text_input(
                        required_label("Correo electrónico"), key="reg_email"
                    )
                    password = st.text_input(
                        required_label("Contraseña (mínimo 10 caracteres)"),
                        type="password",
                        key="reg_password",
                    )
                    submitted = st.form_submit_button(
                        "Enviar solicitud", type="primary", width="stretch"
                    )
                if submitted:
                    result = api(
                        "POST",
                        "/auth/register",
                        json={"full_name": name, "email": email, "password": password},
                    )
                    if result:
                        st.success(
                            "Solicitud enviada. Un administrador debe aprobarla antes del acceso."
                        )
                st.button(
                    "Volver al inicio de sesión",
                    key="register-back-to-login",
                    on_click=set_login_action,
                    args=("login",),
                )
            elif action == "status":
                st.markdown(
                    "<div class='login-caption'>Consulta el acceso a tu cuenta</div>",
                    unsafe_allow_html=True,
                )
                st.info(
                    "Las cuentas nuevas se revisan por un administrador. "
                    "Intenta iniciar sesión para consultar su estado."
                )
                st.button(
                    "Volver al inicio de sesión",
                    key="status-back-to-login",
                    on_click=set_login_action,
                    args=("login",),
                )
            else:
                st.markdown(
                    "<div class='login-caption'>Recupera el acceso a tu cuenta</div>",
                    unsafe_allow_html=True,
                )
                st.caption("Te enviaremos un enlace temporal al correo asociado a tu cuenta.")
                with st.form("password-reset-request"):
                    required_fields_note()
                    email = st.text_input(
                        required_label("Correo electrónico"), key="reset_email"
                    )
                    submitted = st.form_submit_button(
                        "Enviar enlace de recuperación",
                        type="primary",
                        width="stretch",
                    )
                if submitted:
                    result = api(
                        "POST", "/auth/password-reset/request", json={"email": email}
                    )
                    if result:
                        st.success(result["message"])
                st.button(
                    "Volver al inicio de sesión",
                    key="recovery-back-to-login",
                    on_click=set_login_action,
                    args=("login",),
                )


def page_header(title: str, subtitle: str = ""):
    st.markdown(
        f"<div class='page-heading'><div class='eyebrow'>StockFlow / Gestión</div>"
        f"<div class='page-title'>{title}</div>"
        f"<div class='page-subtitle'>{subtitle}</div></div>",
        unsafe_allow_html=True,
    )


def money(value) -> str:
    formatted = f"{Decimal(str(value or 0)):,.2f}"
    colombian_format = formatted.replace(",", "_").replace(".", ",").replace("_", ".")
    return f"COP $ {colombian_format}"


def dashboard():
    page_header("Dashboard", "Resumen general del negocio")
    data = api("GET", "/dashboard")
    if not data:
        return
    metrics = [
        ("Total de productos", data["total_products"]),
        ("Valor del inventario", money(data["inventory_value"])),
        ("Stock bajo", data["low_stock"]),
        ("Productos agotados", data["out_of_stock"]),
        ("Ventas del día", money(data["sales_today"])),
        ("Compras · 30 días", money(data["purchases_30_days"])),
        ("Utilidad estimada · 7 días", money(data["estimated_profit_7_days"])),
    ]
    for row in (metrics[:4], metrics[4:]):
        cols = st.columns(len(row))
        for col, (label, value) in zip(cols, row, strict=True):
            col.metric(label, value)
    st.markdown("")
    chart, activity = st.columns([1.4, 1])
    with chart:
        with st.container(border=True):
            st.subheader("Productos más vendidos")
            if data["top_products"]:
                st.bar_chart({x["product"]: x["units"] for x in data["top_products"]})
            else:
                st.info("Aún no hay ventas confirmadas para mostrar.")
    with activity:
        with st.container(border=True):
            st.subheader("Movimientos recientes")
            if data["recent_movements"]:
                st.dataframe(data["recent_movements"], hide_index=True)
            else:
                st.info("Todavía no hay movimientos de inventario.")


def products_page():
    page_header("Productos", "Administra el catálogo y las existencias")
    filters = st.columns([1, 1])
    search = st.session_state.get("global_search", "").strip()
    status_filter = st.selectbox(
        "Estado del producto", ["Activos", "Archivados", "Todos"], key="product-status-filter"
    )
    categories = api("GET", "/categories") or []
    category_map = {category["name"]: category["id"] for category in categories}
    category = filters[0].selectbox("Categoría", ["Todas"] + list(category_map))
    stock_filter = filters[1].selectbox(
        "Estado de stock", ["Todos", "DISPONIBLE", "STOCK BAJO", "AGOTADO"]
    )
    query = {}
    if search:
        query["q"] = search
    if category in category_map:
        query["category_id"] = category_map[category]
    if status_filter != "Todos":
        query["active"] = status_filter == "Activos"
    products = api("GET", "/products", params=query)
    if products is not None and stock_filter != "Todos":
        products = [product for product in products if product["stock_status"] == stock_filter]
    if products is not None:
        if products:
            st.dataframe(products, hide_index=True)
            with st.expander("Ver o reemplazar imagen de producto"):
                product_options = {
                    f"{product['code']} · {product['name']}": product for product in products
                }
                selected_image_product = st.selectbox(
                    required_label("Producto"),
                    list(product_options),
                    key="product-image-selection",
                )
                selected_product = product_options[selected_image_product]
                if selected_product["image_available"]:
                    image = api_binary(f"/products/{selected_product['id']}/image")
                    if image is not None:
                        st.image(
                            image,
                            width=240,
                            alt=f"Imagen de {selected_product['name']}",
                        )
                else:
                    st.info("Este producto todavía no tiene imagen.")
                if st.session_state.get("user", {}).get("role") == "ADMIN_TOTAL":
                    replacement = st.file_uploader(
                        "Seleccionar imagen (JPG, PNG o WebP; máximo 5 MB)",
                        type=["jpg", "jpeg", "png", "webp"],
                        max_upload_size=5,
                        key="product-image-replacement",
                    )
                    if st.button(
                        "Guardar imagen",
                        type="primary",
                        disabled=replacement is None,
                        key="save-product-image",
                    ):
                        response = api(
                            "POST",
                            f"/products/{selected_product['id']}/image",
                            content=replacement.getvalue(),
                            headers={
                                "Content-Type": replacement.type or "application/octet-stream"
                            },
                        )
                        if response:
                            st.success("Imagen del producto guardada.")
                            st.rerun()
        else:
            st.info("No hay productos que coincidan con estos filtros.")
    if st.session_state.get("user", {}).get("role") == "ADMIN_TOTAL":
        st.subheader("Registrar producto")
        suppliers = api("GET", "/suppliers") or []
        with st.expander("Añadir un producto", expanded=False):
            with st.form("new_product"):
                required_fields_note()
                basic, prices = st.columns(2)
                with basic:
                    st.markdown("**Información básica**")
                    code = st.text_input(required_label("Código"))
                    name = st.text_input(required_label("Nombre"))
                    description = st.text_input("Descripción")
                    category_map = {c["name"]: c["id"] for c in categories}
                    category = st.selectbox("Categoría", ["—"] + list(category_map))
                    supplier_map = {s["name"]: s["id"] for s in suppliers}
                    supplier = st.selectbox("Proveedor", ["—"] + list(supplier_map))
                with prices:
                    st.markdown("**Precios y existencias**")
                    cost = st.number_input("Precio de costo", min_value=0.0, step=1000.0)
                    price = st.number_input("Precio de venta", min_value=0.0, step=1000.0)
                    quantity = st.number_input("Stock inicial", min_value=0, step=1)
                    minimum = st.number_input("Stock mínimo", min_value=0, step=1)
                uploaded_image = st.file_uploader(
                    "Imagen (opcional; JPG, PNG o WebP, máximo 5 MB)",
                    type=["jpg", "jpeg", "png", "webp"],
                    max_upload_size=5,
                    key="new-product-image",
                )
                submitted = st.form_submit_button("Guardar producto", type="primary")
        if submitted:
            result = api(
                "POST",
                "/products",
                json={
                    "code": code,
                    "name": name,
                    "description": description or None,
                    "category_id": category_map.get(category),
                    "supplier_id": supplier_map.get(supplier),
                    "unit_cost": cost,
                    "sale_price": price,
                    "quantity": quantity,
                    "minimum_stock": minimum,
                },
            )
            if result:
                if uploaded_image:
                    image_result = api(
                        "POST",
                        f"/products/{result['id']}/image",
                        content=uploaded_image.getvalue(),
                        headers={
                            "Content-Type": uploaded_image.type or "application/octet-stream"
                        },
                    )
                    if image_result:
                        st.success("Producto e imagen guardados.")
                        st.rerun()
                    else:
                        st.warning(
                            "El producto se guardó, pero no se pudo guardar la imagen. "
                            "Puedes intentarlo de nuevo desde el catálogo."
                        )
                else:
                    st.success("Producto guardado.")
                    st.rerun()

        if products:
            st.subheader("Editar o retirar producto")
            edit_options = {
                f"{product['code']} · {product['name']}": product for product in products
            }
            edit_label = st.selectbox(
                "Producto por editar",
                list(edit_options),
                key="edit-product-selection",
            )
            edit_product = edit_options[edit_label]
            with st.form(f"edit-product-{edit_product['id']}"):
                required_fields_note()
                basic, prices = st.columns(2)
                with basic:
                    code = st.text_input(
                        required_label("Código"),
                        value=edit_product["code"],
                        key=f"edit-product-code-{edit_product['id']}",
                    )
                    name = st.text_input(
                        required_label("Nombre"),
                        value=edit_product["name"],
                        key=f"edit-product-name-{edit_product['id']}",
                    )
                    description = st.text_area(
                        "Descripción",
                        value=edit_product.get("description") or "",
                        key=f"edit-product-description-{edit_product['id']}",
                    )
                    category_names = ["—"] + list(category_map)
                    category_value = edit_product.get("category") or "—"
                    category = st.selectbox(
                        "Categoría",
                        category_names,
                        index=category_names.index(category_value)
                        if category_value in category_names
                        else 0,
                        key=f"edit-product-category-{edit_product['id']}",
                    )
                    supplier_map = {item["name"]: item["id"] for item in suppliers}
                    supplier_names = ["—"] + list(supplier_map)
                    supplier_value = edit_product.get("supplier") or "—"
                    supplier = st.selectbox(
                        "Proveedor",
                        supplier_names,
                        index=supplier_names.index(supplier_value)
                        if supplier_value in supplier_names
                        else 0,
                        key=f"edit-product-supplier-{edit_product['id']}",
                    )
                with prices:
                    cost = st.number_input(
                        "Precio de costo",
                        min_value=0.0,
                        value=float(edit_product["unit_cost"]),
                        step=1000.0,
                        key=f"edit-product-cost-{edit_product['id']}",
                    )
                    price = st.number_input(
                        "Precio de venta",
                        min_value=0.0,
                        value=float(edit_product["sale_price"]),
                        step=1000.0,
                        key=f"edit-product-price-{edit_product['id']}",
                    )
                    minimum = st.number_input(
                        "Stock mínimo",
                        min_value=0,
                        value=edit_product["minimum_stock"],
                        step=1,
                        key=f"edit-product-minimum-{edit_product['id']}",
                    )
                    active = st.checkbox(
                        "Producto activo",
                        value=edit_product["active"],
                        key=f"edit-product-active-{edit_product['id']}",
                    )
                    st.caption(
                        f"Existencias actuales: {edit_product['quantity']}. "
                        "Para cambiarlas, registra un movimiento de inventario."
                    )
                save_edit = st.form_submit_button("Guardar cambios", type="primary")
            if save_edit:
                updated = api(
                    "PUT",
                    f"/products/{edit_product['id']}",
                    json={
                        "code": code,
                        "name": name,
                        "description": description or None,
                        "category_id": category_map.get(category),
                        "supplier_id": supplier_map.get(supplier),
                        "quantity": edit_product["quantity"],
                        "minimum_stock": minimum,
                        "unit_cost": cost,
                        "sale_price": price,
                        "active": active,
                    },
                )
                if updated:
                    st.success("Producto actualizado.")
                    st.rerun()

            if edit_product["active"]:
                confirm_archive = st.checkbox(
                    f"Confirmo retirar {edit_product['name']} del inventario",
                    key=f"confirm-archive-product-{edit_product['id']}",
                )
                if st.button(
                    "Retirar producto del inventario",
                    disabled=not confirm_archive,
                    key=f"archive-product-{edit_product['id']}",
                ):
                    if api("DELETE", f"/products/{edit_product['id']}") is not None:
                        st.success("Producto retirado; se conserva el historial.")
                        st.rerun()


def directory_page(
    title: str,
    path: str,
    fields: list[tuple[str, str, str]],
    *,
    can_create: bool = True,
    can_edit: bool = False,
):
    page_header(title, "Consulta y administra tus registros")
    search = st.text_input("Buscar en la lista", placeholder=f"Buscar {title.lower()}...")
    records = api("GET", path)
    if records and search:
        needle = search.casefold()
        records = [
            record
            for record in records
            if any(
                needle in str(value).casefold() for value in record.values() if value is not None
            )
        ]
    if records is not None:
        if records:
            st.dataframe(records, hide_index=True)
        else:
            st.info("No hay registros que coincidan con tu búsqueda.")
    if can_create:
        with st.expander(f"Registrar {title.rstrip('s').lower()}", expanded=False):
            with st.form(f"new_{path}"):
                required_fields_note()
                values = {}
                for label, key, kind in fields:
                    field_label = required_label(label) if key == "name" else label
                    values[key] = (
                        st.text_input(field_label)
                        if kind == "text"
                        else st.text_area(field_label)
                    )
                submitted = st.form_submit_button("Guardar", type="primary")
            if submitted:
                clean = {key: value or None for key, value in values.items()}
                if "active" not in clean:
                    clean["active"] = True
                result = api("POST", path, json=clean)
                if result:
                    st.success("Registro guardado.")
                    st.rerun()
    if can_edit and records:
        st.subheader(f"Editar {title.lower()}")
        record_options = {
            f"{record['name']} · #{record['id']}": record for record in records
        }
        selected_label = st.selectbox(
            f"{title[:-1] if title.endswith('s') else title} por editar",
            list(record_options),
            key=f"edit-record-{path}",
        )
        selected_record = record_options[selected_label]
        with st.form(f"edit-record-form-{path}-{selected_record['id']}"):
            required_fields_note()
            values = {}
            for label, key, kind in fields:
                field_label = required_label(label) if key == "name" else label
                current = selected_record.get(key) or ""
                widget_key = f"edit-{path}-{selected_record['id']}-{key}"
                values[key] = (
                    st.text_input(field_label, value=current, key=widget_key)
                    if kind == "text"
                    else st.text_area(
                        field_label,
                        value=current,
                        key=widget_key,
                    )
                )
            active = st.checkbox(
                "Registro activo",
                value=selected_record.get("active", True),
                key=f"edit-{path}-{selected_record['id']}-active",
            )
            submitted = st.form_submit_button("Guardar cambios", type="primary")
        if submitted:
            clean = {key: value or None for key, value in values.items()}
            clean["active"] = active
            result = api("PUT", f"{path}/{selected_record['id']}", json=clean)
            if result:
                st.success("Registro actualizado.")
                st.rerun()


def inventory_page():
    page_header("Inventario", "Consulta las existencias disponibles")
    products = api("GET", "/products", params={"active": True})
    if products is not None:
        low_stock = sum(product["stock_status"] == "STOCK BAJO" for product in products)
        out_of_stock = sum(product["stock_status"] == "AGOTADO" for product in products)
        metrics = st.columns(3)
        metrics[0].metric("Productos activos", len(products))
        metrics[1].metric("Stock bajo", low_stock)
        metrics[2].metric("Agotados", out_of_stock)
        st.subheader("Existencias actuales")
        if products:
            columns = st.columns(4)
            for index, product in enumerate(products):
                with columns[index % len(columns)]:
                    with st.container(border=True):
                        if product["image_available"]:
                            image = api_binary(f"/products/{product['id']}/image")
                        else:
                            image = product_image_placeholder()
                        if image is not None:
                            st.image(
                                image,
                                width=110,
                                alt=(
                                    f"Imagen de {product['name']}"
                                    if product["image_available"]
                                    else f"Imagen genérica para {product['name']}"
                                ),
                            )
                        st.markdown(f"**{product['name']}**")
                        st.caption(f"{product['code']} · {product['stock_status']}")
                        st.markdown(
                            f"**Stock:** {product['quantity']} · "
                            f"**Precio:** {money(product['sale_price'])}"
                        )
                        st.caption(
                            f"Mínimo {product['minimum_stock']} · "
                            f"Costo {money(product['unit_cost'])}"
                        )
                        st.caption(
                            f"{product.get('category') or 'Sin categoría'} · "
                            f"{product.get('supplier') or 'Sin proveedor'}"
                        )
                        if product.get("description"):
                            with st.expander("Descripción"):
                                st.write(product["description"])
        else:
            st.info("Todavía no hay productos en el inventario.")
    if st.session_state.get("user", {}).get("role") == "ADMIN_TOTAL":
        with st.expander("Registrar movimiento", expanded=False):
            movements_page(show_title=False)


@st.cache_data
def product_image_placeholder() -> bytes:
    image = Image.new("RGB", (240, 150), "#edf4ff")
    draw = ImageDraw.Draw(image)
    draw.rounded_rectangle(
        (83, 24, 157, 99),
        radius=10,
        fill="#ffffff",
        outline="#b9cff0",
        width=3,
    )
    draw.polygon(
        [(83, 44), (120, 63), (157, 44), (157, 70), (120, 90), (83, 70)],
        fill="#e2edff",
        outline="#2563eb",
    )
    draw.line((120, 63, 120, 98), fill="#2563eb", width=3)
    draw.text((91, 119), "Sin fotografía", fill="#536782")
    output = io.BytesIO()
    image.save(output, format="PNG")
    return output.getvalue()


def movements_page(show_title: bool = True):
    if show_title:
        page_header("Movimientos de inventario", "Entradas, salidas y ajustes trazables")
    if st.session_state.get("user", {}).get("role") == "ADMIN_TOTAL":
        products = api("GET", "/products") or []
        with st.form(f"movement-{show_title}"):
            required_fields_note()
            labels = {f"{p['code']} · {p['name']}": p["id"] for p in products}
            selected = st.selectbox(required_label("Producto"), list(labels) or ["Sin productos"])
            movement_type = st.selectbox(
                required_label("Tipo"), ["ENTRADA", "SALIDA", "AJUSTE"]
            )
            quantity = st.number_input(
                required_label(
                    "Cantidad" if movement_type != "AJUSTE" else "Existencia final"
                ),
                min_value=0 if movement_type == "AJUSTE" else 1,
                step=1,
            )
            reason = st.text_input(required_label("Motivo"))
            submitted = st.form_submit_button("Registrar movimiento", type="primary")
        if submitted and selected in labels:
            if len(reason.strip()) < 3:
                st.error("Describe el motivo con al menos 3 caracteres.")
                return
            result = api(
                "POST",
                "/inventory/movements",
                json={
                    "product_id": labels[selected],
                    "movement_type": movement_type,
                    "quantity": quantity,
                    "reason": reason,
                },
            )
            if result:
                st.success("Movimiento registrado.")
                st.rerun()
    if show_title:
        movement_filter = st.selectbox("Filtrar por tipo", ["Todos", "ENTRADA", "SALIDA", "AJUSTE"])
        params = {} if movement_filter == "Todos" else {"movement_type": movement_filter}
        movements = api("GET", "/inventory/movements", params=params)
        if movements is not None:
            if movements:
                st.dataframe(movements, hide_index=True)
            else:
                st.info("No hay movimientos para mostrar.")


def product_line_editor(
    key: str, products: list[dict], *, include_cost: bool = False
) -> list[dict]:
    count_key = f"{key}_line_count"
    st.session_state.setdefault(count_key, 1)
    if not products:
        st.info("No hay productos activos para agregar.")
        return []

    product_options = {
        f"{product['code']} · {product['name']}": product for product in products
    }
    labels = list(product_options)
    lines = []
    for index in range(st.session_state[count_key]):
        columns = st.columns([3, 1] + ([1.5] if include_cost else []))
        selected = columns[0].selectbox(
            required_label(f"Producto {index + 1}"),
            labels,
            key=f"{key}-line-product-{index}",
        )
        product = product_options[selected]
        quantity = columns[1].number_input(
            required_label("Cantidad"),
            min_value=1,
            step=1,
            key=f"{key}-line-quantity-{index}",
        )
        line = {"product_id": product["id"], "quantity": quantity}
        if include_cost:
            line["unit_cost"] = columns[2].number_input(
                required_label("Costo unitario"),
                min_value=0.0,
                value=float(product["unit_cost"]),
                step=100.0,
                key=f"{key}-line-cost-{index}-{product['id']}",
            )
        lines.append(line)
    return lines


def product_line_controls(key: str) -> None:
    count_key = f"{key}_line_count"
    st.session_state.setdefault(count_key, 1)
    add, remove = st.columns(2)
    if add.button("Agregar otro producto", key=f"{key}-add-line"):
        st.session_state[count_key] += 1
        st.rerun()
    if st.session_state[count_key] > 1 and remove.button(
        "Quitar último producto", key=f"{key}-remove-line"
    ):
        st.session_state[count_key] -= 1
        st.rerun()


def reset_product_lines(key: str) -> None:
    st.session_state[f"{key}_line_count"] = 1
    for widget_key in list(st.session_state):
        if widget_key.startswith(f"{key}-line-"):
            del st.session_state[widget_key]


def sales_page():
    page_header("Ventas", "Registra una venta y descuenta existencias de forma segura")
    if "sale_idempotency_key" not in st.session_state:
        st.session_state.sale_idempotency_key = str(uuid.uuid4())
    products = api("GET", "/products", params={"active": True}) or []
    customers = api("GET", "/customers") or []
    customer_map = {customer["name"]: customer["id"] for customer in customers}
    product_line_controls("sale")
    with st.form("sale"):
        required_fields_note()
        lines = product_line_editor("sale", products)
        customer = st.selectbox("Cliente", ["Venta mostrador"] + list(customer_map))
        payment = st.selectbox("Método de pago", ["Efectivo", "Tarjeta", "Transferencia", "Otro"])
        discount = st.number_input("Descuento autorizado", min_value=0.0, step=100.0)
        notes = st.text_input("Observaciones")
        submitted = st.form_submit_button(
            "Confirmar venta",
            type="primary",
            disabled=not products,
        )
    if submitted and lines:
        if len({line["product_id"] for line in lines}) != len(lines):
            st.warning("Selecciona cada producto una sola vez en la venta.")
            return
        result = api(
            "POST",
            "/sales",
            headers={"Idempotency-Key": st.session_state.sale_idempotency_key},
            json={
                "customer_id": customer_map.get(customer),
                "payment_method": payment,
                "discount": discount,
                "notes": notes or None,
                "items": lines,
            },
        )
        if result:
            st.success(f"Venta #{result['id']} confirmada por {money(result['total'])}.")
            st.session_state.sale_idempotency_key = str(uuid.uuid4())
            reset_product_lines("sale")
            st.rerun()
    st.subheader("Historial de ventas")
    sales = api("GET", "/sales")
    if sales is not None:
        st.dataframe(sales, hide_index=True)
        cancelable = [sale["id"] for sale in sales if sale["status"] == "CONFIRMADA"]
        if cancelable and st.session_state.get("user", {}).get("role") == "ADMIN_TOTAL":
            sale_id = st.selectbox("Cancelar venta confirmada", cancelable)
            if st.button("Cancelar y devolver unidades al inventario"):
                result = api("POST", f"/sales/{sale_id}/cancel")
                if result:
                    st.success("Venta cancelada y movimiento compensatorio registrado.")
                    st.rerun()
    st.subheader("Pedidos")
    with st.form("order"):
        required_fields_note()
        order_products = api("GET", "/products") or []
        order_customers = api("GET", "/customers") or []
        options = {p["name"]: p for p in order_products}
        customer_options = {c["name"]: c["id"] for c in order_customers}
        product = st.selectbox(
            required_label("Producto solicitado"),
            list(options) or ["Sin productos"],
            key="order-product",
        )
        requested = st.number_input(
            required_label("Cantidad solicitada"),
            min_value=1,
            step=1,
            key="order-quantity",
        )
        customer = st.selectbox(
            "Cliente del pedido",
            ["Venta mostrador"] + list(customer_options),
            key="order-customer",
        )
        order_submit = st.form_submit_button("Crear pedido pendiente")
    if order_submit and product in options:
        result = api(
            "POST",
            "/orders",
            json={
                "customer_id": customer_options.get(customer),
                "items": [{"product_id": options[product]["id"], "quantity": requested}],
            },
        )
        if result:
            availability = result["availability"][0]
            st.success(f"Pedido #{result['id']} creado sin descontar inventario.")
            if not availability["sufficient"]:
                st.warning(
                    f"Disponibles: {availability['available']} · "
                    f"solicitados: {availability['requested']}"
                )
            st.rerun()
    orders = api("GET", "/orders")
    if orders is not None:
        st.dataframe(orders, hide_index=True)


def purchases_page():
    page_header("Compras", "Registra pedidos a proveedores y confirma su recepción")
    suppliers = api("GET", "/suppliers") or []
    products = api("GET", "/products", params={"active": True}) or []
    product_line_controls("purchase")
    with st.form("purchase"):
        required_fields_note()
        supplier_map = {s["name"]: s["id"] for s in suppliers}
        supplier = st.selectbox(
            required_label("Proveedor"), list(supplier_map) or ["Sin proveedores"]
        )
        invoice = st.text_input("Número de factura")
        lines = product_line_editor("purchase", products, include_cost=True)
        submitted = st.form_submit_button(
            "Registrar compra",
            type="primary",
            disabled=not suppliers or not products,
        )
    if submitted and supplier in supplier_map and lines:
        if len({line["product_id"] for line in lines}) != len(lines):
            st.warning("Selecciona cada producto una sola vez en la compra.")
            return
        result = api(
            "POST",
            "/purchases",
            json={
                "supplier_id": supplier_map[supplier],
                "invoice_number": invoice or None,
                "items": lines,
            },
        )
        if result:
            st.success(
                f"Compra #{result['id']} guardada. El inventario no cambia hasta confirmar "
                "la recepción."
            )
            reset_product_lines("purchase")
            st.rerun()
    st.subheader("Historial de compras")
    purchases = api("GET", "/purchases")
    if purchases is not None:
        st.dataframe(purchases, hide_index=True)
        pending = [purchase for purchase in purchases if purchase["status"] != "RECIBIDA"]
        if pending and st.session_state.get("user", {}).get("role") == "ADMIN_TOTAL":
            selected_id = st.selectbox(
                "Compra para recibir", [purchase["id"] for purchase in pending]
            )
            detail = api("GET", f"/purchases/{selected_id}")
            if detail:
                receipt_items = [
                    {"item_id": item["id"], "quantity": item["pending_quantity"]}
                    for item in detail["items"]
                    if item["pending_quantity"] > 0
                ]
                if receipt_items and st.button(
                    "Recibir todas las unidades pendientes", type="primary"
                ):
                    key_name = f"receipt-key-{selected_id}"
                    if key_name not in st.session_state:
                        st.session_state[key_name] = str(uuid.uuid4())
                    result = api(
                        "POST",
                        f"/purchases/{selected_id}/receive",
                        headers={"Idempotency-Key": st.session_state[key_name]},
                        json={"items": receipt_items},
                    )
                    if result:
                        st.session_state[key_name] = str(uuid.uuid4())
                        st.success("Recepción confirmada; el inventario fue actualizado.")
                        st.rerun()


def invoice_document(kind: str, data: dict) -> str:
    is_sale = kind == "venta"
    invoice_number = (
        f"V-{data['id']:06d}"
        if is_sale
        else data.get("invoice_number") or f"C-{data['id']:06d}"
    )
    party_label = "Cliente" if is_sale else "Proveedor"
    party = data.get("customer" if is_sale else "supplier") or (
        "Venta mostrador" if is_sale else "Proveedor"
    )
    date = str(data.get("created_at") or "")
    rows = []
    for item in data.get("items", []):
        quantity = int(item["quantity"])
        unit_price = Decimal(str(item.get("unit_price", item.get("unit_cost", 0))))
        line_total = Decimal(str(item.get("subtotal", unit_price * quantity)))
        code = f"<small>{escape(str(item['code']))}</small>" if item.get("code") else ""
        rows.append(
            "<tr>"
            f"<td>{escape(str(item['product']))}{code}</td>"
            f"<td class='number'>{quantity}</td>"
            f"<td class='number'>{money(unit_price)}</td>"
            f"<td class='number'>{money(line_total)}</td>"
            "</tr>"
        )
    totals = (
        f"<p><span>Subtotal</span><strong>{money(data['subtotal'])}</strong></p>"
        f"<p><span>Descuento</span><strong>{money(data['discount'])}</strong></p>"
        if is_sale
        else ""
    )
    payment = (
        f"<p><span>Método de pago</span><strong>{escape(str(data['payment_method']))}</strong></p>"
        if is_sale
        else f"<p><span>Estado</span><strong>{escape(str(data['status']))}</strong></p>"
    )
    return f"""<!doctype html>
<html lang="es">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Factura {escape(invoice_number)} · StockFlow</title>
  <style>
    @page {{ size: A4; margin: 18mm; }}
    * {{ box-sizing: border-box; }}
    body {{ margin: 0; color: #172235; background: #f3f5f8;
      font: 14px/1.5 "Segoe UI", Arial, sans-serif; }}
    main {{ max-width: 820px; margin: 32px auto; padding: 48px;
      background: #fff; box-shadow: 0 8px 32px #17223512; }}
    header {{ display: flex; justify-content: space-between; gap: 24px;
      padding-bottom: 28px; border-bottom: 1px solid #e3e8ef; }}
    .brand {{ color: #1676df; font-size: 24px; font-weight: 750; }}
    .eyebrow {{ color: #728198; font-size: 10px; font-weight: 700;
      letter-spacing: .14em; text-transform: uppercase; }}
    h1 {{ margin: 4px 0; font-size: 26px; letter-spacing: -.03em; }}
    .meta {{ text-align: right; }}
    .meta strong {{ display: block; font-size: 16px; }}
    .parties {{ display: flex; justify-content: space-between; gap: 24px;
      margin: 30px 0; }}
    .parties p {{ margin: 4px 0 0; font-weight: 600; }}
    table {{ width: 100%; border-collapse: collapse; }}
    th {{ padding: 10px 8px; color: #64748b; background: #f6f8fb;
      font-size: 10px; text-align: left; text-transform: uppercase; }}
    td {{ padding: 12px 8px; border-bottom: 1px solid #e8edf3; }}
    .number {{ text-align: right; white-space: nowrap; }}
    small {{ display: block; color: #7a8798; font-size: 10px; }}
    .totals {{ width: min(100%, 300px); margin: 24px 0 0 auto; }}
    .totals p {{ display: flex; justify-content: space-between; margin: 8px 0; }}
    .grand-total {{ padding-top: 12px; border-top: 1px solid #dfe5ec;
      color: #0e1c30; font-size: 18px; }}
    .details {{ margin-top: 18px; color: #59697f; font-size: 12px; }}
    footer {{ margin-top: 48px; padding-top: 14px; border-top: 1px solid #e3e8ef;
      color: #8793a3; font-size: 10px; }}
    @media print {{ body {{ background: white; }} main {{ max-width: none; margin: 0;
      padding: 0; box-shadow: none; }} }}
    @media screen {{ .print {{ position: fixed; top: 16px; right: 16px;
      padding: 10px 16px; border: 0; border-radius: 6px; color: white;
      background: #1676df; cursor: pointer; }} }}
    @media print {{ .print {{ display: none; }} }}
  </style>
</head>
<body>
  <button class="print" onclick="window.print()">Imprimir / Guardar como PDF</button>
  <main>
    <header>
      <div><div class="brand">StockFlow</div>
        <div class="eyebrow">Inventario y operaciones</div></div>
      <div class="meta"><div class="eyebrow">Factura de {kind}</div>
        <h1>{escape(invoice_number)}</h1><span>{escape(date)}</span></div>
    </header>
    <section class="parties"><div><div class="eyebrow">{party_label}</div>
      <p>{escape(str(party))}</p></div><div><div class="eyebrow">Estado</div>
      <p>{escape(str(data['status']))}</p></div></section>
    <table><thead><tr><th>Producto</th><th class="number">Cantidad</th>
      <th class="number">Valor unitario</th><th class="number">Importe</th></tr></thead>
      <tbody>{''.join(rows)}</tbody></table>
    <section class="totals">{totals}
      <p class="grand-total"><span>Total</span><strong>{money(data['total'])}</strong></p>
    </section>
    <section class="details">{payment}</section>
    <footer>Documento de referencia generado por StockFlow.
      Verifique los datos antes de su uso fiscal.</footer>
  </main>
</body>
</html>"""


def invoices_page():
    page_header("Facturas", "Consulta y descarga facturas de ventas y compras")
    sales_tab, purchases_tab = st.tabs(["Facturas de venta", "Facturas de compra"])
    with sales_tab:
        sales = api("GET", "/sales")
        if sales is None:
            return
        if not sales:
            st.info("Aún no hay ventas para mostrar como factura.")
        else:
            st.dataframe(
                [
                    {
                        "Factura": f"V-{sale['id']:06d}",
                        "Fecha": sale["created_at"],
                        "Estado": sale["status"],
                        "Método de pago": sale["payment_method"],
                        "Total": money(sale["total"]),
                    }
                    for sale in sales
                ],
                hide_index=True,
                width="stretch",
            )
            selected_sale = st.selectbox(
                "Selecciona una factura de venta",
                sales,
                format_func=lambda sale: f"V-{sale['id']:06d}",
            )
            items = selected_sale.get("items")
            if items is None:
                st.warning(
                    "La API todavía no entrega el detalle de las facturas. "
                    "Reinicia el servidor de FastAPI y vuelve a cargar esta página."
                )
            else:
                st.dataframe(
                    [
                        {
                            "Código": item["code"],
                            "Producto": item["product"],
                            "Cantidad": item["quantity"],
                            "Precio unitario": money(item["unit_price"]),
                            "Subtotal": money(item["subtotal"]),
                        }
                        for item in items
                    ],
                    hide_index=True,
                    width="stretch",
                )
                document = invoice_document("venta", selected_sale)
                selected_id = selected_sale["id"]
                st.download_button(
                    "Descargar factura de venta imprimible",
                    document,
                    file_name=f"factura-venta-{selected_id}.html",
                    mime="text/html",
                )
    with purchases_tab:
        purchases = api("GET", "/purchases")
        if purchases is None:
            return
        if not purchases:
            st.info("Aún no hay compras para mostrar como factura.")
        else:
            st.dataframe(
                [
                    {
                        "Factura": purchase.get("invoice_number") or f"C-{purchase['id']:06d}",
                        "Fecha": purchase["created_at"],
                        "Estado": purchase["status"],
                        "Total": money(purchase["total"]),
                    }
                    for purchase in purchases
                ],
                hide_index=True,
                width="stretch",
            )
            selected_id = st.selectbox(
                "Selecciona una factura de compra",
                [purchase["id"] for purchase in purchases],
                format_func=lambda purchase_id: next(
                    (
                        purchase.get("invoice_number") or f"C-{purchase_id:06d}"
                        for purchase in purchases
                        if purchase["id"] == purchase_id
                    ),
                    f"C-{purchase_id:06d}",
                ),
            )
            detail = api("GET", f"/purchases/{selected_id}")
            if detail:
                st.dataframe(
                    [
                        {
                            "Producto": item["product"],
                            "Cantidad": item["quantity"],
                            "Costo unitario": money(item["unit_cost"]),
                            "Subtotal": money(
                                Decimal(str(item["unit_cost"])) * item["quantity"]
                            ),
                        }
                        for item in detail["items"]
                    ],
                    hide_index=True,
                    width="stretch",
                )
                document = invoice_document("compra", detail)
                st.download_button(
                    "Descargar factura de compra imprimible",
                    document,
                    file_name=f"factura-compra-{selected_id}.html",
                    mime="text/html",
                )


def reports_page():
    page_header(
        "Reportes y estadísticas", "Indicadores calculados a partir de operaciones persistidas"
    )
    report = api("GET", "/reports/summary")
    if not report:
        return
    cols = st.columns(4)
    for col, (label, key) in zip(
        cols,
        [
            ("Ingresos brutos", "gross_revenue"),
            ("Costo de productos", "product_cost"),
            ("Gastos", "expenses"),
            ("Utilidad estimada", "estimated_profit"),
        ],
        strict=True,
    ):
        col.metric(label, money(report[key]))
    st.caption(
        "Utilidad estimada = ventas confirmadas − costo registrado de productos − "
        "gastos registrados."
    )
    rows = report["sales"]
    st.dataframe(rows, hide_index=True)
    if rows:
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
        if st.session_state.get("user", {}).get("role") == "ADMIN_TOTAL":
            st.download_button(
                "Exportar CSV", buffer.getvalue(), "stockflow-ventas.csv", "text/csv"
            )


def users_page():
    page_header("Usuarios y permisos", "Aprueba solicitudes y administra accesos")
    pending = api("GET", "/auth/requests")
    if pending is None:
        return
    if not pending:
        st.info("No hay solicitudes pendientes.")
    else:
        required_fields_note()
    for person in pending:
        left, role_col, approve_col, reject_col = st.columns([3, 1.5, 1, 1])
        left.write(f"**{person['full_name']}** · {person['email']}")
        role = role_col.selectbox(
            required_label("Rol"),
            ["EMPLEADO", "ADMIN_TOTAL"],
            format_func=role_label,
            key=f"role-{person['id']}",
        )
        if approve_col.button("Aprobar", key=f"approve-{person['id']}"):
            result = api("POST", f"/auth/requests/{person['id']}/approve", json={"role": role})
            if result:
                st.success("Cuenta aprobada.")
                st.rerun()
        if reject_col.button("Rechazar", key=f"reject-{person['id']}"):
            if api("POST", f"/auth/requests/{person['id']}/reject"):
                st.rerun()
    st.subheader("Cuentas activas y suspendidas")
    users = api("GET", "/users")
    if users is not None:
        st.dataframe(
            [
                {
                    "Nombre": person["full_name"],
                    "Correo": person["email"],
                    "Rol": role_label(person["role"]),
                    "Estado": person["status"],
                    "Acceso": "Activo" if person["active"] else "Desactivado",
                }
                for person in users
            ],
            hide_index=True,
        )
        employees = [
            person
            for person in users
            if person["role"] == "EMPLEADO" and person["status"] == "APROBADA"
        ]
        for person in employees:
            identity, state, action = st.columns([3, 1, 1])
            identity.write(f"**{person['full_name']}** · {person['email']}")
            state.write("Activo" if person["active"] else "Desactivado")
            activate = not person["active"]
            if action.button(
                "Activar" if activate else "Desactivar",
                key=f"toggle-employee-{person['id']}",
                type="primary" if activate else "secondary",
            ):
                result = api(
                    "PATCH",
                    f"/users/{person['id']}/status",
                    params={"active": activate},
                )
                if result:
                    st.success(
                        "Cuenta de empleado activada."
                        if activate
                        else "Cuenta de empleado desactivada."
                    )
                    st.rerun()


def settings_page(user: dict):
    page_header("Configuración", "Administra el perfil y las preferencias de StockFlow")
    if user.get("role") != "ADMIN_TOTAL":
        st.warning("Solo un administrador total puede acceder a la configuración.")
        return

    section = st.session_state.get("config_section")
    if not section:
        sections = [
            ("company", "Empresa", "Perfil e información del negocio", "▤"),
            ("inventory", "Inventario", "Umbrales y alertas de existencias", "▣"),
            ("users", "Usuarios", "Solicitudes, roles y accesos", "♙"),
            ("notifications", "Notificaciones", "Avisos por correo electrónico", "✉"),
            ("security", "Seguridad", "Políticas de acceso y contraseñas", "◇"),
            ("backups", "Respaldos", "Descargar una copia de los datos", "▤"),
        ]
        for start in range(0, len(sections), 2):
            columns = st.columns(2)
            for column, (key, title, description, icon) in zip(
                columns, sections[start : start + 2], strict=True
            ):
                with column:
                    with st.container(border=True):
                        st.markdown(
                            f"<div class='eyebrow'>{icon} &nbsp; PREFERENCIAS</div>",
                            unsafe_allow_html=True,
                        )
                        st.subheader(title)
                        st.caption(description)
                        if st.button(
                            f"Abrir {title.lower()}",
                            key=f"settings-open-{key}",
                            width="stretch",
                        ):
                            st.session_state.config_section = key
                            st.rerun()
        return

    if st.button("← Volver a configuración"):
        st.session_state.pop("config_section", None)
        st.rerun()

    if section == "users":
        users_page()
        return

    config = api("GET", "/settings")
    if config is None:
        return

    if section == "company":
        page_header("Perfil de empresa", "Información que identifica a tu negocio")
        with st.form("company-profile"):
            required_fields_note()
            company_name = st.text_input(
                required_label("Nombre del negocio"), value=config["company_name"]
            )
            tax_id = st.text_input("Identificación fiscal", value=config.get("tax_id") or "")
            phone = st.text_input("Teléfono", value=config.get("phone") or "")
            email = st.text_input("Correo del negocio", value=config.get("email") or "")
            address = st.text_area("Dirección", value=config.get("address") or "")
            submitted = st.form_submit_button("Guardar perfil", type="primary")
        if submitted:
            result = api(
                "PUT",
                "/settings",
                json={
                    **config,
                    "company_name": company_name,
                    "tax_id": tax_id or None,
                    "phone": phone or None,
                    "email": email or None,
                    "address": address or None,
                },
            )
            if result:
                st.success("Perfil de empresa guardado.")
                st.rerun()
    elif section == "inventory":
        page_header("Inventario", "Define el umbral general para los avisos de existencias")
        st.caption(
            "Este umbral controla los avisos por correo. El mínimo de stock de cada producto "
            "se conserva como un ajuste independiente."
        )
        with st.form("inventory-settings"):
            required_fields_note()
            threshold = st.number_input(
                required_label("Avisar cuando queden estas unidades o menos"),
                min_value=0,
                max_value=1_000_000,
                step=1,
                value=config["low_stock_threshold"],
            )
            submitted = st.form_submit_button("Guardar inventario", type="primary")
        if submitted:
            result = api(
                "PUT",
                "/settings",
                json={**config, "low_stock_threshold": threshold},
            )
            if result:
                st.success("Umbral de inventario guardado.")
                st.rerun()
    elif section == "notifications":
        page_header("Notificaciones", "Configura avisos administrativos por correo")
        if config["smtp_configured"]:
            st.success(
                f"Correo saliente configurado: {config['smtp_host']}:{config['smtp_port']} "
                f"({'TLS' if config['smtp_starttls'] else 'sin TLS'}). "
                "Las credenciales permanecen protegidas en el entorno de la API."
            )
        else:
            st.warning(
                "El correo saliente no está configurado. Define SMTP_HOST y SMTP_FROM_EMAIL "
                "en el entorno de la API antes de activar avisos."
            )
        with st.form("notification-settings"):
            required_fields_note()
            notify_low_stock = st.checkbox(
                "Avisar cuando un producto cruce el umbral de stock bajo",
                value=config["notify_low_stock"],
            )
            notify_pending_users = st.checkbox(
                "Avisar cuando alguien solicite acceso",
                value=config["notify_pending_users"],
            )
            recipient_label = "Correo que recibirá los avisos"
            if notify_low_stock or notify_pending_users:
                recipient_label = required_label(recipient_label)
            recipient = st.text_input(
                recipient_label,
                value=config.get("notification_email") or "",
            )
            submitted = st.form_submit_button("Guardar notificaciones", type="primary")
        if submitted:
            result = api(
                "PUT",
                "/settings",
                json={
                    **config,
                    "notification_email": recipient or None,
                    "notify_low_stock": notify_low_stock,
                    "notify_pending_users": notify_pending_users,
                },
            )
            if result:
                st.success("Preferencias de notificación guardadas.")
                st.rerun()
    elif section == "security":
        page_header("Seguridad", "Políticas activas para acceso y recuperación")
        cols = st.columns(3)
        cols[0].metric("Vigencia de sesión", f"{config['jwt_expire_minutes']} min")
        cols[1].metric(
            "Vigencia de recuperación", f"{config['password_reset_expire_minutes']} min"
        )
        cols[2].metric(
            "Espera entre solicitudes", f"{config['password_reset_cooldown_seconds']} s"
        )
        st.info(
            "Estas políticas se administran desde el entorno protegido de la API. "
            "La clave de firma JWT y las credenciales SMTP nunca se muestran ni se guardan "
            "en el perfil de la empresa."
        )
        if config["smtp_configured"]:
            st.caption("El transporte de correo está configurado.")
        else:
            st.caption("El transporte de correo no está configurado.")
    elif section == "backups":
        page_header("Respaldos", "Descarga una copia de los datos de StockFlow")
        st.warning(
            "El archivo contiene información personal y hashes de credenciales. "
            "Guárdalo solo en una ubicación protegida. La interfaz permite exportar, "
            "pero no restaurar, respaldos."
        )
        confirm_backup = st.checkbox(
            "Entiendo que el respaldo contiene datos sensibles.",
            key="confirm-settings-backup",
        )
        if st.button(
            "Generar respaldo", type="primary", disabled=not confirm_backup
        ):
            backup = api("GET", "/settings/backup")
            if backup is not None:
                st.session_state.settings_backup = json.dumps(
                    backup, ensure_ascii=False, indent=2
                )
                st.session_state.settings_backup_name = (
                    f"stockflow-backup-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
                )
        backup_data = st.session_state.get("settings_backup")
        if backup_data:
            st.download_button(
                "Descargar copia de seguridad",
                backup_data,
                file_name=st.session_state.settings_backup_name,
                mime="application/json",
            )


@st.fragment(run_every="5s")
def notification_bell():
    pending = api("GET", "/auth/requests")
    if pending is None:
        return
    with st.popover(
        str(len(pending)) if pending else "Avisos",
        icon=":material/notifications:",
        help="Solicitudes nuevas de acceso",
        width="stretch",
    ):
        st.subheader("Solicitudes de acceso")
        if not pending:
            st.info("No hay solicitudes pendientes.")
        else:
            st.caption(
                f"{len(pending)} solicitud(es) pendiente(s). "
                "La lista se actualiza automáticamente cada 5 segundos."
            )
            for person in pending[:10]:
                st.write(f"**{person['full_name']}**")
                st.caption(person["email"])
            if len(pending) > 10:
                st.caption(f"Y {len(pending) - 10} solicitud(es) más.")
            st.info("Abre **Usuarios y permisos** para aprobar o rechazar las solicitudes.")


def main():
    if not st.session_state.get("token"):
        login_view()
        return
    user = st.session_state.get("user", {})
    with st.sidebar:
        st.markdown(
            "<div class='brand'><span class='brand-mark'>S</span> StockFlow</div>",
            unsafe_allow_html=True,
        )
        is_admin = user.get("role") == "ADMIN_TOTAL"
        nav_items = NAV if is_admin else [
            item
            for item in NAV
            if item[1] not in {"Usuarios y permisos", "Configuración", "Reportes y estadísticas"}
        ]
        selected = st.radio(
            "NAVEGACIÓN",
            [f"{icon}  {label}" for icon, label in nav_items],
            label_visibility="collapsed",
        )
        st.divider()
        st.caption(
            f"{user.get('full_name', 'Usuario')} · {role_label(user.get('role', ''))}"
        )
        if st.button("Cerrar sesión", width="stretch"):
            st.session_state.clear()
            st.rerun()
    header_columns = st.columns(
        [4, 1, 2] if is_admin else [4, 2],
        vertical_alignment="center",
    )
    search_col = header_columns[0]
    with search_col:
        st.text_input(
            "Búsqueda rápida",
            placeholder="Buscar productos por nombre o código",
            key="global_search",
            label_visibility="collapsed",
        )
    profile_column = header_columns[-1]
    if is_admin:
        with header_columns[1]:
            notification_bell()
    with profile_column:
        initials = "".join(part[0] for part in user.get("full_name", "U").split()[:2]).upper()
        st.markdown(
            f"<div class='top-profile'><span class='avatar'>{initials}</span>"
            f"<div><div class='profile-name'>{user.get('full_name', '')}</div>"
            f"<div class='profile-role'>{role_label(user.get('role', ''))}</div></div></div>",
            unsafe_allow_html=True,
        )
    page = selected.split("  ", maxsplit=1)[-1]
    if not is_admin and page in {
        "Usuarios y permisos",
        "Configuración",
        "Reportes y estadísticas",
    }:
        st.warning("Solo un administrador total puede acceder a esta sección.")
        return
    if page == "Dashboard":
        dashboard()
    elif page == "Productos":
        products_page()
    elif page == "Inventario":
        inventory_page()
    elif page == "Facturas":
        invoices_page()
    elif page == "Proveedores":
        directory_page(
            "Proveedores",
            "/suppliers",
            [
                ("Nombre / empresa", "name", "text"),
                ("Tipo de proveedor", "supplier_type", "text"),
                ("NIT / identificación fiscal", "tax_id", "text"),
                ("Teléfono", "phone", "text"),
                ("Correo electrónico", "email", "text"),
                ("Dirección", "address", "area"),
            ],
            can_create=is_admin,
            can_edit=is_admin,
        )
    elif page == "Clientes":
        directory_page(
            "Clientes",
            "/customers",
            [
                ("Nombre", "name", "text"),
                ("Identificación", "identification", "text"),
                ("Teléfono", "phone", "text"),
                ("Correo electrónico", "email", "text"),
                ("Dirección", "address", "area"),
            ],
            can_edit=is_admin,
        )
    elif page == "Compras":
        purchases_page()
    elif page == "Ventas":
        sales_page()
    elif page == "Movimientos de inventario":
        movements_page()
    elif page == "Reportes y estadísticas":
        reports_page()
    elif page == "Usuarios y permisos":
        users_page()
    elif page == "Configuración":
        settings_page(user)
    else:
        page_header("Configuración", "Preferencias de la aplicación")


main()
