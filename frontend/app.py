from __future__ import annotations

import base64
import copy
import csv
import io
import json
import os
import time
import uuid
from datetime import datetime
from decimal import Decimal
from html import escape

import httpx
import streamlit as st
from PIL import Image, ImageDraw

try:
    API_URL = os.getenv("API_URL") or st.secrets["API_URL"]
except (FileNotFoundError, KeyError):
    API_URL = "http://127.0.0.1:8001"
API_URL = str(API_URL).rstrip("/")
API_GET_CACHE_TTL_SECONDS = 2.0
API_BINARY_CACHE_TTL_SECONDS = 60.0
API_GET_CACHE_MAX_ENTRIES = 128
AUTH_STORAGE_KEY = "stockflow-auth-storage"
AUTH_STORAGE_JS = """
const STORAGE_KEY = "stockflow-auth-session-v1";
const IDLE_TIMEOUT_MS = 5 * 60 * 1000;
const HEARTBEAT_INTERVAL_MS = 60 * 1000;
const instances = new WeakMap();

function readStoredAuth() {
  const raw = sessionStorage.getItem(STORAGE_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw);
  } catch (error) {
    if (!(error instanceof SyntaxError)) throw error;
    sessionStorage.removeItem(STORAGE_KEY);
    return null;
  }
}

export default function (component) {
  const { data, parentElement, setStateValue } = component;
  let instance = instances.get(parentElement);

  if (!instance) {
    instance = {
      token: null,
      lastActivity: 0,
      lastStoredAt: 0,
      lastHeartbeat: 0,
      heartbeat: 0,
      expiryTimer: null,
      initialized: false,
    };

    const publish = (expired = false) => {
      setStateValue("auth", {
        ready: true,
        token: instance.token,
        expired,
        heartbeat: instance.heartbeat,
      });
    };

    const save = () => {
      if (!instance.token) return;
      sessionStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({ token: instance.token, lastActivity: instance.lastActivity }),
      );
      instance.lastStoredAt = Date.now();
    };

    const clear = (expired) => {
      window.clearTimeout(instance.expiryTimer);
      instance.token = null;
      instance.lastActivity = 0;
      instance.lastStoredAt = 0;
      instance.lastHeartbeat = 0;
      instance.heartbeat = 0;
      sessionStorage.removeItem(STORAGE_KEY);
      publish(expired);
    };

    const scheduleExpiry = () => {
      window.clearTimeout(instance.expiryTimer);
      if (!instance.token) return;
      const remaining = IDLE_TIMEOUT_MS - (Date.now() - instance.lastActivity);
      instance.expiryTimer = window.setTimeout(
        () => clear(true),
        Math.max(0, remaining),
      );
    };

    const activate = (token, lastActivity = Date.now(), notifyPython = false) => {
      instance.token = token;
      instance.lastActivity = lastActivity;
      instance.lastStoredAt = Date.now();
      instance.lastHeartbeat = Date.now();
      instance.initialized = true;
      save();
      scheduleExpiry();
      if (notifyPython) publish();
    };

    const onActivity = () => {
      if (!instance.token) return;
      const now = Date.now();
      if (now - instance.lastActivity >= IDLE_TIMEOUT_MS) {
        clear(true);
        return;
      }
      instance.lastActivity = now;
      if (now - instance.lastStoredAt >= 1000) save();
      scheduleExpiry();
      if (now - instance.lastHeartbeat >= HEARTBEAT_INTERVAL_MS) {
        instance.lastHeartbeat = now;
        instance.heartbeat += 1;
        publish();
      }
    };

    const restore = () => {
      const stored = readStoredAuth();
      const now = Date.now();
      if (
        stored &&
        typeof stored.token === "string" &&
        Number.isFinite(stored.lastActivity) &&
        stored.lastActivity <= now &&
        now - stored.lastActivity < IDLE_TIMEOUT_MS
      ) {
        activate(stored.token, stored.lastActivity, true);
        return;
      }
      if (stored) {
        clear(true);
        return;
      }
      instance.initialized = true;
      publish();
    };

    document.addEventListener("pointerdown", onActivity, true);
    document.addEventListener("pointermove", onActivity, { capture: true, passive: true });
    document.addEventListener("keydown", onActivity, true);
    document.addEventListener("touchstart", onActivity, { capture: true, passive: true });
    window.addEventListener("scroll", onActivity, { capture: true, passive: true });

    instance.applyData = (nextData) => {
      if (nextData?.clearSession) {
        instance.initialized = true;
        clear(false);
        return;
      }
      if (nextData?.token && nextData.token !== instance.token) {
        activate(nextData.token);
        return;
      }
      if (!instance.initialized) restore();
      else if (instance.token) {
        if (Date.now() - instance.lastActivity >= IDLE_TIMEOUT_MS) clear(true);
        else scheduleExpiry();
      }
    };

    instance.cleanup = () => {
      window.clearTimeout(instance.expiryTimer);
      document.removeEventListener("pointerdown", onActivity, true);
      document.removeEventListener("pointermove", onActivity, true);
      document.removeEventListener("keydown", onActivity, true);
      document.removeEventListener("touchstart", onActivity, true);
      window.removeEventListener("scroll", onActivity, true);
    };
    instances.set(parentElement, instance);
  }

  instance.applyData(data);
  return instance.cleanup;
}
"""
_AUTH_STORAGE_COMPONENT = st.components.v2.component(
    "stockflow_auth_storage",
    html="<span hidden></span>",
    js=AUTH_STORAGE_JS,
)
NAV = [
    (":material/dashboard:", "Dashboard"),
    (":material/inventory_2:", "Inventario"),
    (":material/category:", "Productos"),
    (":material/receipt_long:", "Facturas"),
    (":material/local_shipping:", "Proveedores"),
    (":material/groups:", "Clientes"),
    (":material/shopping_bag:", "Compras"),
    (":material/point_of_sale:", "Ventas"),
    (":material/swap_horiz:", "Movimientos de inventario"),
    (":material/analytics:", "Reportes y estadísticas"),
    (":material/manage_accounts:", "Usuarios y permisos"),
    (":material/settings:", "Configuración"),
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
    .st-key-open-profile-avatar button {
      display:grid; place-items:center; width:36px; min-height:36px; padding:0;
      border:1px solid #dce9ff; border-radius:50%; color:#1458b8;
      background:var(--blue-light); font-weight:700;
    }
    .st-key-open-profile-avatar button:hover {
      border-color:#9bbfff; color:#104b9e; background:#deebff;
    }
    .st-key-open-profile-avatar button:focus-visible {
      outline:3px solid #7db4ff; outline-offset:2px;
    }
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


def clear_authentication() -> None:
    st.session_state.pop("token", None)
    st.session_state.pop("user", None)
    st.session_state.pop("auth_last_heartbeat", None)
    st.session_state["auth_clear_requested"] = True
    st.session_state.pop("api_get_cache", None)
    st.session_state.pop("api_binary_cache", None)
    st.rerun()


def api(method: str, path: str, **kwargs):
    headers = kwargs.pop("headers", {})
    method = method.upper()
    cache_key = None
    cache = None
    if method == "GET":
        cache_key = json.dumps([path, kwargs.get("params")], sort_keys=True, default=str)
        cache = st.session_state.setdefault("api_get_cache", {})
        now = time.monotonic()
        expired_keys = [key for key, (expires_at, _) in cache.items() if expires_at <= now]
        for key in expired_keys:
            cache.pop(key, None)
        cached_response = cache.get(cache_key)
        if cached_response:
            return copy.deepcopy(cached_response[1])
    else:
        st.session_state.pop("api_get_cache", None)
        st.session_state.pop("api_binary_cache", None)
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
        if response.status_code == 401 and token:
            clear_authentication()
        st.error(api_error_message(response), icon=":material/error:")
        return None
    if response.status_code == 204 or not response.content:
        return {}
    result = response.json()
    if cache is not None and cache_key is not None:
        while len(cache) >= API_GET_CACHE_MAX_ENTRIES:
            cache.pop(next(iter(cache)))
        cache[cache_key] = (
            time.monotonic() + API_GET_CACHE_TTL_SECONDS,
            copy.deepcopy(result),
        )
    return result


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
    if response.status_code >= 500:
        return (
            f"Error interno del servidor (HTTP {response.status_code}). "
            "La solicitud no se completó; revisa los registros de la API."
        )
    return (
        f"No se pudo completar la solicitud (HTTP {response.status_code}). "
        "Verifica los datos e intenta de nuevo."
    )


def api_binary(path: str) -> bytes | None:
    cache = st.session_state.setdefault("api_binary_cache", {})
    now = time.monotonic()
    expired_keys = [key for key, (expires_at, _) in cache.items() if expires_at <= now]
    for key in expired_keys:
        cache.pop(key, None)
    cached_image = cache.get(path)
    if cached_image:
        return cached_image[1]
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
        if response.status_code == 401 and token:
            clear_authentication()
        st.error(api_error_message(response), icon=":material/error:")
        return None
    content = response.content
    while len(cache) >= API_GET_CACHE_MAX_ENTRIES:
        cache.pop(next(iter(cache)))
    cache[path] = (time.monotonic() + API_BINARY_CACHE_TTL_SECONDS, content)
    return content


def set_login_action(action: str) -> None:
    st.session_state.login_action = action
    st.query_params["access"] = action


def initialize_authentication() -> bool:
    component_state = st.session_state.get(AUTH_STORAGE_KEY, {})
    stored_auth = (
        component_state.get("auth", {})
        if isinstance(component_state, dict)
        else {}
    )
    if stored_auth.get("expired"):
        st.session_state.pop("token", None)
        st.session_state.pop("user", None)
        st.session_state["auth_clear_requested"] = True

    clear_requested = bool(st.session_state.pop("auth_clear_requested", False))
    if clear_requested:
        st.session_state.pop(AUTH_STORAGE_KEY, None)

    component_result = _AUTH_STORAGE_COMPONENT(
        key=AUTH_STORAGE_KEY,
        data={
            "token": st.session_state.get("token"),
            "clearSession": clear_requested,
        },
        default={
            "auth": {
                "ready": False,
                "token": None,
                "expired": False,
                "heartbeat": 0,
            }
        },
        on_auth_change=lambda: None,
    )
    auth_state = component_result.auth
    if clear_requested:
        return False
    if not auth_state or not auth_state.get("ready"):
        st.info("Comprobando la sesión...")
        st.stop()
    if auth_state.get("expired"):
        st.session_state.pop("token", None)
        st.session_state.pop("user", None)
        st.session_state["auth_clear_requested"] = True
        st.rerun()

    token = st.session_state.get("token")
    if not token and auth_state.get("token"):
        token = auth_state["token"]
        st.session_state.token = token
        user = api("GET", "/auth/me")
        if user is None:
            st.stop()
        st.session_state.user = user
    if not token:
        return False
    if not st.session_state.get("user"):
        user = api("GET", "/auth/me")
        if user is None:
            st.stop()
        st.session_state.user = user

    heartbeat = int(auth_state.get("heartbeat", 0))
    last_heartbeat = int(st.session_state.get("auth_last_heartbeat", 0))
    if heartbeat > last_heartbeat:
        st.session_state.auth_last_heartbeat = heartbeat
        refreshed = api("POST", "/auth/heartbeat")
        if refreshed:
            st.session_state.token = refreshed["access_token"]
            st.rerun()
    return True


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
                    st.error("La contraseña debe tener al menos 10 caracteres.")
                elif new_password != confirmation:
                    st.error("Las contraseñas no coinciden.")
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
                        st.session_state.auth_last_heartbeat = 0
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


POUNDS_TO_KILOGRAMS = Decimal("0.45359237")


def stock_quantity(quantity, unit: str) -> Decimal:
    value = Decimal(str(quantity))
    return value * POUNDS_TO_KILOGRAMS if unit == "LB" else value


def product_stock_label(product: dict) -> str:
    quantity = Decimal(str(product["quantity"]))
    if product.get("unit_type") != "PESO":
        return f"{quantity:g} unidades"
    pounds = quantity / POUNDS_TO_KILOGRAMS
    return f"{quantity:g} kg · {pounds:.3f} lb"


def current_search() -> str:
    return str(st.session_state.get("page_search", "")).strip()


def filter_search_results(
    records: list[dict], query: str, keys: tuple[str, ...]
) -> list[dict]:
    needle = query.casefold().strip()
    if not needle:
        return records
    matches = []
    for record in records:
        values = [
            str(record.get(key) if record.get(key) is not None else "") for key in keys
        ]
        if "invoice_number" in keys and record.get("id") is not None:
            if "customer" in record:
                values.append(f"V-{record['id']:06d}")
            elif "supplier" in record or "supplier_id" in record:
                values.append(
                    str(record.get("invoice_number") or f"C-{record['id']:06d}")
                )
        if any(needle in value.casefold() for value in values):
            matches.append(record)
    return matches


def dashboard():
    page_header("Dashboard", "Resumen general del negocio")
    search = current_search()
    if search:
        products = api("GET", "/products", params={"q": search, "active": True})
        if products is not None:
            st.subheader("Productos encontrados")
            if products:
                st.dataframe(
                    [
                        {
                            "Código": item["code"],
                            "Producto": item["name"],
                            "Categoría": item.get("category") or "Sin categoría",
                            "Existencias": product_stock_label(item),
                            "Estado": item["stock_status"],
                        }
                        for item in products
                    ],
                    hide_index=True,
                    width="stretch",
                )
            else:
                st.info("No se encontraron productos con esa búsqueda.")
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
    search = current_search()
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
            is_admin = st.session_state.get("user", {}).get("role") == "ADMIN_TOTAL"
            for product in products:
                with st.container(border=True):
                    columns = st.columns([3, 1.5, 0.45, 0.45] if is_admin else [3, 1])
                    columns[0].markdown(f"**{product['name']}**")
                    displayed_price = (
                        product["sale_price_per_kg"]
                        if product.get("unit_type") == "PESO"
                        else product["sale_price"]
                    )
                    columns[0].caption(
                        f"{product['code']} · {product_stock_label(product)} · "
                        f"{money(displayed_price)}"
                    )
                    columns[0].caption(
                        f"Categoría: {product.get('category') or 'Sin categoría'}"
                    )
                    description = (product.get("description") or "").strip()
                    if description:
                        columns[0].write(description)
                    else:
                        columns[0].caption("Sin descripción")
                    columns[1].markdown(f"**{product['stock_status']}**")
                    if is_admin:
                        if columns[2].button(
                            ":material/edit:",
                            key=f"edit-product-action-{product['id']}",
                            help=f"Editar {product['name']}",
                        ):
                            st.session_state.product_edit_id = product["id"]
                            st.rerun()
                        if product["active"] and columns[3].button(
                            ":material/delete:",
                            key=f"delete-product-action-{product['id']}",
                            help=f"Retirar {product['name']} del inventario",
                        ):
                            request_confirmation(
                                "Retirar producto",
                                "El producto dejará de estar disponible. Sus existencias "
                                "se registrarán como una salida y el historial se conservará.",
                                "archive_product",
                                {"product_id": product["id"]},
                                confirm_label="Retirar producto",
                                details=[
                                    {"Producto": product["name"]},
                                    {"Existencias que saldrán": product_stock_label(product)},
                                ],
                                danger=True,
                            )
            selected_product_id = st.session_state.get("product_edit_id")
            edit_product = next(
                (product for product in products if product["id"] == selected_product_id),
                None,
            )
            if edit_product and is_admin:
                available_suppliers = api("GET", "/suppliers") or []
                available_suppliers = [
                    supplier
                    for supplier in available_suppliers
                    if supplier.get("active", True)
                    or supplier["id"] == edit_product.get("supplier_id")
                ]
                render_product_editor(
                    edit_product,
                    categories,
                    available_suppliers,
                )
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
                            complete_action("Imagen del producto actualizada con éxito.")
        else:
            st.info("No hay productos que coincidan con estos filtros.")
    if st.session_state.get("user", {}).get("role") == "ADMIN_TOTAL":
        st.subheader("Registrar producto")
        suppliers = api("GET", "/suppliers", params={"active": True}) or []
        with st.expander("Añadir un producto", expanded=False):
            with st.form("new_product"):
                required_fields_note()
                basic, prices = st.columns(2)
                with basic:
                    st.markdown("**Información básica**")
                    code = st.text_input(required_label("Código"))
                    name = st.text_input(required_label("Nombre"))
                    description = st.text_area(required_label("Descripción"))
                    category_map = {c["name"]: c["id"] for c in categories}
                    category_options = list(category_map) or ["Sin categorías disponibles"]
                    category = st.selectbox(
                        required_label("Categoría"),
                        category_options,
                        disabled=not category_map,
                    )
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
                submitted = st.form_submit_button(
                    "Guardar producto", type="primary", width="stretch"
                )
        if submitted:
            if not description.strip():
                st.error("Escribe una descripción para el producto.")
            elif category not in category_map:
                st.error("Selecciona una categoría válida para el producto.")
            else:
                result = api(
                    "POST",
                    "/products",
                    json={
                        "code": code,
                        "name": name,
                        "description": description.strip(),
                        "category_id": category_map[category],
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
                            complete_action("Producto agregado al inventario con éxito.")
                        else:
                            st.success("Producto agregado al inventario con éxito.")
                            st.error(
                                "El producto se guardó, pero no se pudo guardar la imagen. "
                                "Puedes intentarlo de nuevo desde el catálogo."
                            )
                    else:
                        complete_action("Producto agregado al inventario con éxito.")

@st.dialog("Editar producto", width="large", dismissible=False, icon=":material/edit:")
def render_product_editor(
    edit_product: dict, categories: list[dict], suppliers: list[dict]
) -> None:
    st.subheader(f"Editar producto · {edit_product['name']}")
    category_map = {item["name"]: item["id"] for item in categories}
    supplier_map = {item["name"]: item["id"] for item in suppliers}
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
            if edit_product.get("unit_type") == "PESO":
                price_per_kg = st.number_input(
                    "Precio de venta por kilo",
                    min_value=0.0,
                    value=float(edit_product.get("sale_price_per_kg") or 0),
                    step=1000.0,
                    key=f"edit-product-price-kg-{edit_product['id']}",
                )
                price_per_lb = st.number_input(
                    "Precio de venta por libra",
                    min_value=0.0,
                    value=float(edit_product.get("sale_price_per_lb") or 0),
                    step=1000.0,
                    key=f"edit-product-price-lb-{edit_product['id']}",
                )
                price = price_per_kg
            else:
                price = st.number_input(
                    "Precio de venta",
                    min_value=0.0,
                    value=float(edit_product["sale_price"]),
                    step=1000.0,
                    key=f"edit-product-price-{edit_product['id']}",
                )
                price_per_kg = float(edit_product.get("sale_price_per_kg") or 0)
                price_per_lb = float(edit_product.get("sale_price_per_lb") or 0)
            vat_applies = st.checkbox(
                "Aplicar IVA del 19%",
                value=float(edit_product.get("vat_rate") or 0) == 19,
                key=f"edit-product-vat-{edit_product['id']}",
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
                f"Existencias actuales: {product_stock_label(edit_product)}. "
                "Para cambiarlas, registra un movimiento de inventario."
            )
        save_edit = st.form_submit_button(
            "Guardar cambios", type="primary", width="stretch"
        )
    if save_edit:
        product_data = {
            "code": code,
            "name": name,
            "description": description or None,
            "category_id": category_map.get(category),
            "supplier_id": supplier_map.get(supplier),
            "quantity": edit_product["quantity"],
            "minimum_stock": minimum,
            "unit_cost": cost,
            "sale_price": price,
            "unit_type": edit_product.get("unit_type", "UNIDAD"),
            "sale_price_per_kg": price_per_kg,
            "sale_price_per_lb": price_per_lb,
            "vat_rate": 19 if vat_applies else 0,
            "active": active,
        }
        if edit_product["active"] and not active:
            request_confirmation(
                "Desactivar producto",
                f"También se guardarán los demás cambios del formulario. "
                f"{edit_product['name']} dejará de estar disponible para nuevas ventas.",
                "update_product",
                {
                    "product_id": edit_product["id"],
                    "data": product_data,
                    "notice": "Producto editado con éxito.",
                },
                confirm_label="Desactivar producto",
                details=[
                    {
                        "Producto": edit_product["name"],
                        "Estado actual": "Activo",
                        "Nuevo estado": "Inactivo",
                    }
                ],
            )
        else:
            updated = api(
                "PUT",
                f"/products/{edit_product['id']}",
                json=product_data,
            )
            if updated:
                st.session_state.pop("product_edit_id", None)
                complete_action("Producto editado con éxito.")
    if st.button("Cancelar edición", key=f"cancel-edit-product-{edit_product['id']}"):
        st.session_state.pop("product_edit_id", None)
        st.rerun()


def directory_record_type(path: str) -> str:
    return {"suppliers": "proveedor", "customers": "cliente"}.get(
        path.strip("/"), "registro"
    )


@st.dialog("Editar registro", width="large", dismissible=False, icon=":material/edit:")
def render_directory_editor(
    record_type: str,
    path: str,
    fields: list[tuple[str, str, str]],
    record: dict,
) -> None:
    record_type_label = record_type.capitalize()
    st.subheader(f"Editar {record_type} · {record['name']}")
    with st.form(f"edit-directory-form-{path}-{record['id']}"):
        required_fields_note()
        values = {}
        for label, key, kind in fields:
            field_label = required_label(label) if key == "name" else label
            current = record.get(key) or ""
            widget_key = f"edit-directory-{path}-{record['id']}-{key}"
            values[key] = (
                st.text_input(field_label, value=current, key=widget_key)
                if kind == "text"
                else st.text_area(field_label, value=current, key=widget_key)
            )
        active = st.checkbox(
            f"{record_type_label} activo",
            value=record.get("active", True),
            key=f"edit-directory-{path}-{record['id']}-active",
        )
        submitted = st.form_submit_button(
            "Guardar cambios", type="primary", width="stretch"
        )
    if submitted:
        clean = {key: value or None for key, value in values.items()}
        clean["active"] = active
        if record.get("active", True) and not active:
            request_confirmation(
                f"Retirar {record_type}",
                f"{record['name']} dejará de estar disponible para nuevas operaciones. "
                "Su historial se conservará.",
                "update_directory_record",
                {
                    "path": path,
                    "record_id": record["id"],
                    "data": clean,
                    "notice": (
                        f"{record_type_label} retirado con éxito; se conserva el historial."
                    ),
                },
                confirm_label=f"Retirar {record_type}",
                details=[
                    {
                        "Registro": record["name"],
                        "Estado actual": "Activo",
                        "Nuevo estado": "Inactivo",
                    }
                ],
                danger=True,
            )
        else:
            updated = api("PUT", f"{path}/{record['id']}", json=clean)
            if updated:
                st.session_state.pop("directory_edit", None)
                notice = (
                    f"{record_type_label} activado con éxito."
                    if active and not record.get("active", True)
                    else f"{record_type_label} editado con éxito."
                )
                complete_action(notice)
    if st.button("Cancelar edición", key=f"cancel-directory-edit-{path}-{record['id']}"):
        st.session_state.pop("directory_edit", None)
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
    search = current_search()
    records = api("GET", path)
    if records is not None and search:
        records = filter_search_results(
            records,
            search,
            tuple(key for _, key, _ in fields) + ("id",),
        )
    if records is not None:
        if records:
            for record in records:
                with st.container(border=True):
                    columns = (
                        st.columns([3, 1, 0.45, 0.45])
                        if can_edit
                        else st.columns([3, 1])
                    )
                    columns[0].markdown(f"**{record['name']}**")
                    for label, key, _ in fields:
                        if key == "name":
                            continue
                        value = record.get(key)
                        if value:
                            columns[0].caption(f"{label}: {value}")
                    columns[1].markdown(
                        "**ACTIVO**" if record.get("active", True) else "**INACTIVO**"
                    )
                    if can_edit:
                        if columns[2].button(
                            ":material/edit:",
                            key=f"edit-directory-{path}-{record['id']}",
                            help=f"Editar {record['name']}",
                        ):
                            st.session_state.directory_edit = {
                                "path": path,
                                "record_id": record["id"],
                            }
                            st.rerun()
                        if record.get("active", True) and columns[3].button(
                            ":material/delete:",
                            key=f"delete-directory-{path}-{record['id']}",
                            help=f"Retirar {record['name']}",
                        ):
                            record_type = directory_record_type(path)
                            record_data = {
                                key: record.get(key)
                                for _, key, _ in fields
                            }
                            record_data["active"] = False
                            request_confirmation(
                                f"Retirar {record_type}",
                                f"{record['name']} dejará de estar disponible para nuevas "
                                "operaciones. Su historial se conservará.",
                                "update_directory_record",
                                {
                                    "path": path,
                                    "record_id": record["id"],
                                    "data": record_data,
                                    "notice": (
                                        f"{record_type.capitalize()} retirado con éxito; "
                                        "se conserva el historial."
                                    ),
                                },
                                confirm_label=f"Retirar {record_type}",
                                details=[
                                    {
                                        "Registro": record["name"],
                                        "Estado actual": "Activo",
                                        "Nuevo estado": "Inactivo",
                                    }
                                ],
                                danger=True,
                            )
        else:
            st.info("No hay registros que coincidan con tu búsqueda.")
    if can_create:
        record_type = directory_record_type(path)
        with st.expander(f"Registrar {record_type}", expanded=False):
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
                submitted = st.form_submit_button(
                    "Guardar", type="primary", width="stretch"
                )
            if submitted:
                clean = {key: value or None for key, value in values.items()}
                if "active" not in clean:
                    clean["active"] = True
                result = api("POST", path, json=clean)
                if result:
                    complete_action(f"{record_type.capitalize()} agregado con éxito.")
    edit_state = st.session_state.get("directory_edit")
    if edit_state and edit_state.get("path") != path:
        st.session_state.pop("directory_edit", None)
        edit_state = None
    if can_edit and records and edit_state:
        selected_record = next(
            (record for record in records if record["id"] == edit_state["record_id"]),
            None,
        )
        if selected_record:
            record_type = directory_record_type(path)
            render_directory_editor(record_type, path, fields, selected_record)


def inventory_page():
    page_header("Inventario", "Consulta las existencias disponibles")
    products = api(
        "GET",
        "/products",
        params={"active": True, **({"q": current_search()} if current_search() else {})},
    )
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
                        current_stock_price = (
                            product["sale_price_per_kg"]
                            if product.get("unit_type") == "PESO"
                            else product["sale_price"]
                        )
                        st.markdown(
                            f"**Stock:** {product_stock_label(product)} · "
                            f"**Precio:** {money(current_stock_price)}"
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
    if not show_title and st.session_state.get("user", {}).get("role") == "ADMIN_TOTAL":
        products = api("GET", "/products") or []
        with st.form(f"movement-{show_title}"):
            required_fields_note()
            labels = {f"{p['code']} · {p['name']}": p["id"] for p in products}
            selected = st.selectbox(required_label("Producto"), list(labels) or ["Sin productos"])
            selected_product = next(
                (product for product in products if labels.get(selected) == product["id"]),
                None,
            )
            movement_type = st.selectbox(
                required_label("Tipo"), ["ENTRADA", "SALIDA", "AJUSTE"]
            )
            weighted = selected_product and selected_product.get("unit_type") == "PESO"
            quantity = st.number_input(
                required_label(
                    "Cantidad (kg)"
                    if weighted and movement_type != "AJUSTE"
                    else "Existencia final (kg)"
                    if weighted
                    else "Cantidad"
                    if movement_type != "AJUSTE"
                    else "Existencia final"
                ),
                min_value=0.0 if movement_type == "AJUSTE" else 0.001 if weighted else 1,
                step=0.1 if weighted else 1,
                format="%.3f" if weighted else "%d",
            )
            reason = st.text_input(required_label("Motivo"))
            submitted = st.form_submit_button(
                "Registrar movimiento", type="primary", width="stretch"
            )
        if submitted and selected in labels:
            if len(reason.strip()) < 3:
                st.error("Describe el motivo con al menos 3 caracteres.")
                return
            product = selected_product
            current_quantity = product["quantity"]
            new_quantity = {
                "ENTRADA": current_quantity + quantity,
                "SALIDA": current_quantity - quantity,
                "AJUSTE": quantity,
            }[movement_type]
            if new_quantity < 0:
                st.error(f"No hay existencias suficientes de {product['name']} para esa salida.")
                return
            request_confirmation(
                "Confirmar movimiento de inventario",
                f"Se registrará un movimiento de tipo {movement_type.lower()} para "
                f"{product['name']}.",
                "inventory_movement",
                {
                    "product_id": product["id"],
                    "movement_type": movement_type,
                    "quantity": quantity,
                    "reason": reason,
                },
                confirm_label="Registrar movimiento",
                details=[
                    {
                        "Producto": product["name"],
                        "Existencia actual": product_stock_label(product),
                        "Existencia después": new_quantity,
                        "Motivo": reason,
                    }
                ],
                danger=movement_type == "SALIDA" or new_quantity < current_quantity,
            )
    if show_title:
        movement_filter = st.selectbox("Filtrar por tipo", ["Todos", "ENTRADA", "SALIDA", "AJUSTE"])
        params = {} if movement_filter == "Todos" else {"movement_type": movement_filter}
        movements = api("GET", "/inventory/movements", params=params)
        if movements is not None:
            movements = filter_search_results(
                movements,
                current_search(),
                ("id", "product", "type", "quantity", "reason", "user", "created_at"),
            )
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
        columns = st.columns([2.5, 1, 1, 1.5] if include_cost else [3, 1, 1])
        selected = columns[0].selectbox(
            required_label(f"Producto {index + 1}"),
            labels,
            key=f"{key}-line-product-{index}",
        )
        product = product_options[selected]
        weighted = product.get("unit_type") == "PESO"
        unit_options = ["KG", "LB"] if weighted else ["UNIDAD"]
        unit = columns[1].selectbox(
            required_label("Vender por"),
            unit_options,
            format_func=lambda value: {
                "UNIDAD": "Unidad",
                "KG": "Kilogramos (kg)",
                "LB": "Libras (lb)",
            }[value],
            disabled=not weighted,
            key=f"{key}-line-unit-{index}",
        )
        quantity = columns[2].number_input(
            required_label(f"Cantidad ({unit.lower()})"),
            min_value=0.001 if weighted else 1,
            step=0.1 if weighted else 1,
            format="%.3f" if weighted else "%d",
            key=f"{key}-line-quantity-{index}",
        )
        line = {"product_id": product["id"], "quantity": quantity, "unit": unit}
        unit_price = (
            product["sale_price_per_kg"]
            if unit == "KG"
            else product["sale_price_per_lb"]
            if unit == "LB"
            else product["sale_price"]
        )
        st.caption(
            f"Disponible: {product_stock_label(product)} · "
            f"Precio por {unit.lower()}: {money(unit_price)}"
        )
        if include_cost:
            default_cost = Decimal(str(product["unit_cost"]))
            if weighted and unit == "LB":
                default_cost *= POUNDS_TO_KILOGRAMS
            cost_unit = "libra" if unit == "LB" else "kilo" if weighted else "unidad"
            line["unit_cost"] = columns[3].number_input(
                required_label(f"Costo por {cost_unit}"),
                min_value=0.0,
                value=float(default_cost),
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


def purchase_line_editor(
    products: list[dict], categories: list[dict], *, allow_new_products: bool
) -> list[dict]:
    count_key = "purchase_line_count"
    st.session_state.setdefault(count_key, 1)
    if not products and not allow_new_products:
        st.info(
            "No hay productos activos para agregar. "
            "Solicita a un administrador que registre uno."
        )
        return []

    product_options = {f"{p['code']} · {p['name']}": p for p in products}
    category_options = {"Sin categoría": None}
    category_options.update({category["name"]: category["id"] for category in categories})
    lines = []

    for index in range(st.session_state[count_key]):
        can_select_new = allow_new_products
        mode_options = (
            ["Producto del catálogo", "Nuevo producto"]
            if products and can_select_new
            else ["Producto del catálogo"]
            if products
            else ["Nuevo producto"]
        )
        mode = (
            st.selectbox(
                f"Tipo de producto {index + 1}",
                mode_options,
                key=f"purchase-line-mode-{index}",
            )
            if len(mode_options) > 1
            else mode_options[0]
        )

        if mode == "Producto del catálogo":
            columns = st.columns([3, 1, 1.5])
            selected = columns[0].selectbox(
                required_label(f"Producto {index + 1}"),
                list(product_options),
                key=f"purchase-line-product-{index}",
            )
            product = product_options[selected]
            weighted = product.get("unit_type") == "PESO"
            unit = "UNIDAD"
            if weighted:
                columns = st.columns([2.5, 0.8, 1, 1.5])
                unit = columns[1].selectbox(
                    "Unidad",
                    ["KG", "LB"],
                    key=f"purchase-line-unit-{index}",
                )
                quantity_column, cost_column = 2, 3
            else:
                quantity_column, cost_column = 1, 2
            quantity = columns[quantity_column].number_input(
                required_label("Cantidad"),
                min_value=0.001 if weighted else 1,
                step=0.1 if weighted else 1,
                format="%.3f" if weighted else "%d",
                key=f"purchase-line-quantity-{index}",
            )
            default_cost = Decimal(str(product["unit_cost"]))
            if weighted and unit == "LB":
                default_cost *= POUNDS_TO_KILOGRAMS
            cost_unit = "libra" if unit == "LB" else "kilo" if weighted else "unidad"
            unit_cost = columns[cost_column].number_input(
                required_label(f"Costo por {cost_unit}"),
                min_value=0.0,
                value=float(default_cost),
                step=100.0,
                key=f"purchase-line-cost-{index}-{product['id']}",
            )
            lines.append(
                {
                    "product_id": product["id"],
                    "quantity": quantity,
                    "unit": unit,
                    "unit_cost": unit_cost,
                }
            )
            continue

        st.markdown(f"**Datos del producto nuevo {index + 1}**")
        identity = st.columns([1, 2, 2])
        code = identity[0].text_input(
            required_label("Código"),
            max_chars=60,
            key=f"purchase-line-code-{index}",
        )
        name = identity[1].text_input(
            required_label("Nombre"),
            max_chars=160,
            key=f"purchase-line-name-{index}",
        )
        category = identity[2].selectbox(
            "Categoría (opcional)",
            list(category_options),
            key=f"purchase-line-category-{index}",
        )
        prices = st.columns(3)
        sale_price = prices[0].number_input(
            required_label("Precio de venta"),
            min_value=0.0,
            step=100.0,
            key=f"purchase-line-sale-price-{index}",
        )
        quantity = prices[1].number_input(
            required_label("Cantidad"),
            min_value=1,
            step=1,
            key=f"purchase-line-quantity-{index}",
        )
        unit_cost = prices[2].number_input(
            required_label("Costo unitario de compra"),
            min_value=0.0,
            step=100.0,
            key=f"purchase-line-cost-{index}",
        )
        lines.append(
            {
                "new_product": {
                    "code": code.strip(),
                    "name": name.strip(),
                    "category_id": category_options[category],
                    "sale_price": sale_price,
                },
                "quantity": quantity,
                "unit_cost": unit_cost,
            }
        )
    return lines


@st.dialog(
    "Agregar productos a la compra",
    width="large",
    dismissible=False,
    icon=":material/add_shopping_cart:",
)
def add_purchase_products_dialog(
    batch_id: str,
    categories: list[dict],
    products: list[dict],
    supplier_id: int | None,
    invoice_number: str,
) -> None:
    count_key = f"purchase-new-count-{batch_id}"
    st.session_state.setdefault(count_key, 1)
    st.caption(
        "Combina productos nuevos y del catálogo en una misma compra. Las existencias se sumarán "
        "al inventario cuando confirmes la recepción."
    )
    add_column, remove_column = st.columns(2)
    if add_column.button("Agregar otro producto", key=f"purchase-new-add-{batch_id}"):
        st.session_state[count_key] += 1
        st.rerun()
    if st.session_state[count_key] > 1 and remove_column.button(
        "Quitar último producto", key=f"purchase-new-remove-{batch_id}"
    ):
        st.session_state[count_key] -= 1
        st.rerun()

    category_options = {"Sin categoría": None, "Crear nueva categoría": None}
    category_options.update({item["name"]: item["id"] for item in categories})
    product_options = {f"{item['code']} · {item['name']}": item for item in products}
    lines = []
    for index in range(st.session_state[count_key]):
        with st.container(border=True):
            st.markdown(f"**Producto {index + 1}**")
            line_type = (
                st.selectbox(
                    "Tipo de producto",
                    ["Producto nuevo", "Producto existente"],
                    key=f"purchase-new-line-type-{batch_id}-{index}",
                )
                if products
                else "Producto nuevo"
            )
            if line_type == "Producto existente":
                selected = st.selectbox(
                    required_label("Producto"),
                    list(product_options),
                    key=f"purchase-existing-product-{batch_id}-{index}",
                )
                product = product_options[selected]
                weighted = product.get("unit_type") == "PESO"
                purchase_unit = "UNIDAD"
                if weighted:
                    purchase_unit = st.selectbox(
                        "Unidad de compra",
                        ["KG", "LB"],
                        key=f"purchase-existing-unit-{batch_id}-{index}",
                    )
                purchase_columns = st.columns(2)
                quantity = purchase_columns[0].number_input(
                    required_label("Cantidad a comprar"),
                    min_value=0.001 if weighted else 1,
                    step=0.1 if weighted else 1,
                    format="%.3f" if weighted else "%d",
                    key=f"purchase-existing-quantity-{batch_id}-{index}",
                )
                default_cost = Decimal(str(product["unit_cost"]))
                if weighted and purchase_unit == "LB":
                    default_cost *= POUNDS_TO_KILOGRAMS
                cost_unit = (
                    "libra"
                    if purchase_unit == "LB"
                    else "kilo"
                    if weighted
                    else "unidad"
                )
                unit_cost = purchase_columns[1].number_input(
                    required_label(f"Precio de compra por {cost_unit}"),
                    min_value=0.0,
                    value=float(default_cost),
                    step=100.0,
                    key=f"purchase-existing-cost-{batch_id}-{index}-{product['id']}",
                )
                lines.append(
                    {
                        "product_id": product["id"],
                        "quantity": quantity,
                        "unit": purchase_unit,
                        "unit_cost": unit_cost,
                    }
                )
                continue

            unit_type = st.selectbox(
                "Se vende por",
                ["Unidad", "Peso (kg o lb)"],
                key=f"purchase-new-type-{batch_id}-{index}",
            )
            weighted = unit_type == "Peso (kg o lb)"
            identity = st.columns([1, 2, 2])
            code = identity[0].text_input(
                required_label("Código"),
                max_chars=60,
                key=f"purchase-new-code-{batch_id}-{index}",
            )
            name = identity[1].text_input(
                required_label("Nombre"),
                max_chars=160,
                key=f"purchase-new-name-{batch_id}-{index}",
            )
            category = identity[2].selectbox(
                "Categoría",
                list(category_options),
                key=f"purchase-new-category-{batch_id}-{index}",
            )
            category_name = None
            if category == "Crear nueva categoría":
                category_name = st.text_input(
                    required_label("Nombre de la nueva categoría"),
                    max_chars=100,
                    key=f"purchase-new-category-name-{batch_id}-{index}",
                ).strip()
            if weighted:
                buying = st.columns(3)
                quantity_unit = buying[0].number_input(
                    required_label("Cantidad a comprar"),
                    min_value=0.001,
                    step=0.1,
                    format="%.3f",
                    key=f"purchase-new-quantity-{batch_id}-{index}",
                )
                purchase_unit = buying[1].selectbox(
                    "Unidad de compra",
                    ["KG", "LB"],
                    key=f"purchase-new-purchase-unit-{batch_id}-{index}",
                )
                unit_cost = buying[2].number_input(
                    required_label(
                        f"Precio de compra por {'libra' if purchase_unit == 'LB' else 'kilo'}"
                    ),
                    min_value=0.0,
                    step=100.0,
                    key=f"purchase-new-cost-{batch_id}-{index}",
                )
                equivalent_kg = Decimal(str(quantity_unit))
                equivalent_lb = equivalent_kg / POUNDS_TO_KILOGRAMS
                if purchase_unit == "LB":
                    equivalent_lb = Decimal(str(quantity_unit))
                    equivalent_kg *= POUNDS_TO_KILOGRAMS
                equivalents = st.columns(2)
                equivalents[0].number_input(
                    "Kilos",
                    min_value=0.0,
                    value=float(equivalent_kg),
                    format="%.3f",
                    disabled=True,
                    key=f"purchase-new-kg-{batch_id}-{index}",
                )
                equivalents[1].number_input(
                    "Libras",
                    min_value=0.0,
                    value=float(equivalent_lb),
                    format="%.3f",
                    disabled=True,
                    key=f"purchase-new-lb-{batch_id}-{index}",
                )
                selling = st.columns(3)
                sale_price_per_kg = selling[0].number_input(
                    required_label("Precio de venta por kilo"),
                    min_value=0.0,
                    step=100.0,
                    key=f"purchase-new-sale-kg-{batch_id}-{index}",
                )
                sale_price_per_lb = selling[1].number_input(
                    required_label("Precio de venta por libra"),
                    min_value=0.0,
                    step=100.0,
                    key=f"purchase-new-sale-lb-{batch_id}-{index}",
                )
                vat_applies = selling[2].checkbox(
                    "Aplicar IVA del 19%",
                    key=f"purchase-new-vat-{batch_id}-{index}",
                )
                lines.append(
                    {
                        "new_product": {
                            "code": code.strip(),
                            "name": name.strip(),
                            "category_id": category_options[category],
                            "category_name": category_name,
                            "unit_type": "PESO",
                            "sale_price": sale_price_per_kg,
                            "sale_price_per_kg": sale_price_per_kg,
                            "sale_price_per_lb": sale_price_per_lb,
                            "vat_rate": 19 if vat_applies else 0,
                        },
                        "quantity": quantity_unit,
                        "unit": purchase_unit,
                        "unit_cost": unit_cost,
                    }
                )
            else:
                pricing = st.columns(4)
                quantity = pricing[0].number_input(
                    required_label("Cantidad a comprar"),
                    min_value=1,
                    step=1,
                    key=f"purchase-new-quantity-{batch_id}-{index}",
                )
                unit_cost = pricing[1].number_input(
                    required_label("Precio de compra por unidad"),
                    min_value=0.0,
                    step=100.0,
                    key=f"purchase-new-cost-{batch_id}-{index}",
                )
                sale_price = pricing[2].number_input(
                    required_label("Precio de venta por unidad"),
                    min_value=0.0,
                    step=100.0,
                    key=f"purchase-new-sale-{batch_id}-{index}",
                )
                vat_applies = pricing[3].checkbox(
                    "Aplicar IVA del 19%",
                    key=f"purchase-new-vat-{batch_id}-{index}",
                )
                lines.append(
                    {
                        "new_product": {
                            "code": code.strip(),
                            "name": name.strip(),
                            "category_id": category_options[category],
                            "category_name": category_name,
                            "unit_type": "UNIDAD",
                            "sale_price": sale_price,
                            "vat_rate": 19 if vat_applies else 0,
                        },
                        "quantity": quantity,
                        "unit": "UNIDAD",
                        "unit_cost": unit_cost,
                    }
                )

    save_column, cancel_column = st.columns(2)
    if save_column.button(
        "Guardar productos y registrar compra",
        type="primary",
        key=f"purchase-new-save-{batch_id}",
    ):
        incomplete = [
            str(index + 1)
            for index, line in enumerate(lines)
            if "new_product" in line
            and (not line["new_product"]["code"] or not line["new_product"]["name"])
        ]
        if incomplete:
            st.error(
                "Completa el código y el nombre de los productos "
                f"(línea(s): {', '.join(incomplete)})."
            )
            return
        empty_categories = [
            str(index + 1)
            for index, line in enumerate(lines)
            if "new_product" in line
            and line["new_product"].get("category_name") == ""
        ]
        if empty_categories:
            st.error(
                "Escribe el nombre de la categoría nueva "
                f"(línea(s): {', '.join(empty_categories)})."
            )
            return
        existing_products_by_id = {product["id"]: product for product in products}
        codes = [
            line["new_product"]["code"].casefold()
            if "new_product" in line
            else existing_products_by_id[line["product_id"]]["code"].casefold()
            for line in lines
        ]
        if len(set(codes)) != len(codes):
            st.error("Cada producto debe aparecer una sola vez en la compra.")
            return
        result = api(
            "POST",
            "/purchases",
            json={
                "supplier_id": supplier_id,
                "invoice_number": invoice_number or None,
                "items": lines,
            },
        )
        if result:
            st.session_state["last_purchase_notice"] = {
                "id": result["id"],
                "new_product_count": sum("new_product" in line for line in lines),
            }
            st.session_state.pop("purchase_product_modal_id", None)
            st.rerun()
    if cancel_column.button("Cancelar", key=f"purchase-new-cancel-{batch_id}"):
        st.session_state.pop("purchase_product_modal_id", None)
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
    customers = api("GET", "/customers", params={"active": True}) or []
    customer_map = {customer["name"]: customer["id"] for customer in customers}
    product_line_controls("sale")
    with st.container(border=True):
        st.markdown("**Productos de la venta**")
        required_fields_note()
        lines = product_line_editor("sale", products)
        sale_columns = st.columns(2)
        customer = sale_columns[0].selectbox(
            "Cliente",
            ["Venta mostrador"] + list(customer_map),
            key="sale-customer",
        )
        payment = sale_columns[1].selectbox(
            "Método de pago",
            ["Efectivo", "Tarjeta", "Transferencia", "Otro"],
            key="sale-payment",
        )
        discount = st.number_input(
            "Descuento autorizado",
            min_value=0.0,
            step=100.0,
            key="sale-discount",
        )
        notes = st.text_input("Observaciones", key="sale-notes")
        submitted = st.button(
            "Revisar venta",
            type="primary",
            width="stretch",
            disabled=not products,
            key="review-sale",
        )
    if submitted and lines:
        if len({line["product_id"] for line in lines}) != len(lines):
            st.error("Selecciona cada producto una sola vez en la venta.")
            return
        product_by_id = {product["id"]: product for product in products}
        insufficient = [
            product_by_id[line["product_id"]]["name"]
            for line in lines
            if stock_quantity(line["quantity"], line["unit"])
            > Decimal(str(product_by_id[line["product_id"]]["quantity"]))
        ]
        if insufficient:
            st.error(f"Existencias insuficientes para: {', '.join(insufficient)}.")
            return
        line_amounts = []
        subtotal = Decimal("0")
        tax_total = Decimal("0")
        for line in lines:
            product = product_by_id[line["product_id"]]
            unit_price = Decimal(
                str(
                    product["sale_price_per_kg"]
                    if line["unit"] == "KG"
                    else product["sale_price_per_lb"]
                    if line["unit"] == "LB"
                    else product["sale_price"]
                )
            )
            line_subtotal = unit_price * Decimal(str(line["quantity"]))
            line_tax = (
                line_subtotal * Decimal(str(product.get("vat_rate") or 0)) / Decimal("100")
            ).quantize(Decimal("0.01"))
            subtotal += line_subtotal
            tax_total += line_tax
            line_amounts.append((unit_price, line_subtotal, line_tax))
        line_details = [
            {
                "Código": product_by_id[line["product_id"]]["code"],
                "Producto": product_by_id[line["product_id"]]["name"],
                "Cantidad": f"{line['quantity']} {line['unit'].lower()}",
                "Precio unitario": money(line_amounts[index][0]),
                "Existencia actual": product_stock_label(product_by_id[line["product_id"]]),
                "IVA": money(line_amounts[index][2]),
                "Subtotal": money(line_amounts[index][1] + line_amounts[index][2]),
            }
            for index, line in enumerate(lines)
        ]
        if Decimal(str(discount)) > subtotal:
            st.error("El descuento supera el subtotal de la venta.")
            return
        total = subtotal + tax_total - Decimal(str(discount))
        sale_payload = {
            "customer_id": customer_map.get(customer),
            "payment_method": payment,
            "discount": discount,
            "notes": notes or None,
            "items": lines,
        }
        request_confirmation(
            "Revisar venta",
            f"Confirma la venta para {customer}: {len(lines)} producto(s), "
            f"subtotal {money(subtotal)}, IVA {money(tax_total)}, "
            f"descuento {money(discount)} y total {money(total)}. "
            "Al confirmar se descontarán "
            "las existencias.",
            "create_sale",
            {
                "data": sale_payload,
                "idempotency_key": st.session_state.sale_idempotency_key,
            },
            confirm_label="Confirmar venta",
            details=line_details,
        )
    last_sale_invoice_id = st.session_state.get("last_sale_invoice_id")
    if last_sale_invoice_id:
        last_sale_invoice = api("GET", f"/sales/{last_sale_invoice_id}")
        if last_sale_invoice:
            st.subheader("Factura de la última venta")
            render_sale_invoice(last_sale_invoice, "last-sale")
    st.subheader("Historial de ventas")
    sales = api("GET", "/sales")
    if sales is not None:
        visible_sales = filter_search_results(
            sales,
            current_search(),
            (
                "id",
                "invoice_number",
                "customer",
                "status",
                "payment_method",
                "created_at",
                "total",
            ),
        )
        if visible_sales:
            st.dataframe(visible_sales, hide_index=True)
        else:
            st.info("No se encontraron ventas con esa búsqueda.")
        cancelable = [
            sale["id"] for sale in visible_sales if sale["status"] == "CONFIRMADA"
        ]
        if cancelable and st.session_state.get("user", {}).get("role") == "ADMIN_TOTAL":
            sale_id = st.selectbox("Cancelar venta confirmada", cancelable)
            if st.button("Cancelar y devolver unidades al inventario"):
                selected_sale = next(sale for sale in visible_sales if sale["id"] == sale_id)
                request_confirmation(
                    "Cancelar venta",
                    "La venta se anulará y las unidades vendidas se devolverán al inventario.",
                    "cancel_sale",
                    {"sale_id": sale_id},
                    confirm_label="Cancelar venta y devolver existencias",
                    details=[
                        {
                            "Factura": f"V-{sale_id:06d}",
                            "Cliente": selected_sale["customer"],
                            "Total": money(selected_sale["total"]),
                        }
                    ],
                    danger=True,
                )
    st.subheader("Pedidos")
    with st.container(border=True):
        required_fields_note()
        order_products = api("GET", "/products") or []
        order_customers = api("GET", "/customers", params={"active": True}) or []
        options = {p["name"]: p for p in order_products}
        customer_options = {c["name"]: c["id"] for c in order_customers}
        product = st.selectbox(
            required_label("Producto solicitado"),
            list(options) or ["Sin productos"],
            key="order-product",
        )
        selected_product = options.get(product)
        weighted_order = selected_product and selected_product.get("unit_type") == "PESO"
        unit = st.selectbox(
            required_label("Solicitar por"),
            ["KG", "LB"] if weighted_order else ["UNIDAD"],
            format_func=lambda value: {
                "UNIDAD": "Unidad",
                "KG": "Kilogramos (kg)",
                "LB": "Libras (lb)",
            }[value],
            disabled=not weighted_order,
            key="order-unit",
        )
        requested = st.number_input(
            required_label(f"Cantidad solicitada ({unit.lower()})"),
            min_value=0.001 if weighted_order else 1,
            step=0.1 if weighted_order else 1,
            format="%.3f" if weighted_order else "%d",
            key="order-quantity",
        )
        customer = st.selectbox(
            "Cliente del pedido",
            ["Venta mostrador"] + list(customer_options),
            key="order-customer",
        )
        order_submit = st.button(
            "Crear pedido pendiente",
            type="primary",
            width="stretch",
            key="create-order",
        )
    if order_submit and product in options:
        result = api(
            "POST",
            "/orders",
            json={
                "customer_id": customer_options.get(customer),
                "items": [
                    {
                        "product_id": options[product]["id"],
                        "quantity": requested,
                        "unit": unit,
                    }
                ],
            },
        )
        if result:
            availability = result["availability"][0]
            st.session_state["last_order_notice"] = result["id"]
            if not availability["sufficient"]:
                st.session_state["last_order_shortage"] = (
                    availability["available"],
                    availability["requested"],
                    availability["unit"],
                )
            st.rerun()
    order_notice_id = st.session_state.pop("last_order_notice", None)
    if order_notice_id is not None:
        st.success(f"Pedido #{order_notice_id} creado con éxito. No descontó inventario.")
        shortage = st.session_state.pop("last_order_shortage", None)
        if shortage:
            st.warning(
                f"Disponibles: {shortage[0]} {shortage[2].lower()} · "
                f"solicitados: {shortage[1]} {shortage[2].lower()}"
            )
    orders = api("GET", "/orders")
    if orders is not None:
        visible_orders = filter_search_results(
            orders, current_search(), ("id", "customer_id", "status", "created_at")
        )
        if visible_orders:
            st.dataframe(visible_orders, hide_index=True)


def purchases_page():
    page_header("Compras", "Registra compras, con proveedor opcional, y confirma su recepción")
    suppliers = api("GET", "/suppliers", params={"active": True}) or []
    products = api("GET", "/products", params={"active": True}) or []
    categories = api("GET", "/categories") or []
    can_create_new_products = st.session_state.get("user", {}).get("role") == "ADMIN_TOTAL"
    if can_create_new_products:
        st.info(
            "Combina productos nuevos y existentes en una compra; el inventario aumentará "
            "al confirmar su recepción."
        )
    supplier_map = {s["name"]: s["id"] for s in suppliers}
    supplier = st.selectbox(
        "Proveedor (opcional)",
        ["—"] + list(supplier_map),
        key="purchase-supplier",
    )
    invoice = st.text_input("Número de factura", key="purchase-invoice")
    if can_create_new_products and st.button(
        "Agregar productos",
        type="primary",
        icon=":material/add:",
        key="open-purchase-product-dialog",
    ):
        st.session_state["purchase_product_modal_id"] = str(uuid.uuid4())
    modal_id = st.session_state.get("purchase_product_modal_id")
    if can_create_new_products and modal_id:
        add_purchase_products_dialog(
            modal_id,
            categories,
            products,
            supplier_map.get(supplier),
            invoice.strip(),
        )
    product_line_controls("purchase")
    lines = purchase_line_editor(
        products,
        categories,
        allow_new_products=False,
    )
    submitted = st.button(
        "Registrar compra",
        type="primary",
        disabled=not lines,
    )
    if submitted and lines:
        incomplete_products = [
            index + 1
            for index, line in enumerate(lines)
            if "new_product" in line
            and (not line["new_product"]["code"] or not line["new_product"]["name"])
        ]
        if incomplete_products:
            st.error(
                "Completa el código y el nombre de cada producto nuevo "
                f"(línea(s): {', '.join(map(str, incomplete_products))})."
            )
            return
        product_by_id = {product["id"]: product for product in products}
        line_codes = [
            (
                line["new_product"]["code"]
                if "new_product" in line
                else product_by_id[line["product_id"]]["code"]
            ).casefold()
            for line in lines
        ]
        if len(set(line_codes)) != len(line_codes):
            st.error("Selecciona cada producto una sola vez en la compra.")
            return
        result = api(
            "POST",
            "/purchases",
            json={
                "supplier_id": supplier_map.get(supplier),
                "invoice_number": invoice or None,
                "items": lines,
            },
        )
        if result:
            st.session_state["last_purchase_notice"] = {
                "id": result["id"],
                "new_product_count": sum("new_product" in line for line in lines),
            }
            reset_product_lines("purchase")
            st.session_state.pop("purchase-supplier", None)
            st.session_state.pop("purchase-invoice", None)
            st.rerun()
    purchase_notice = st.session_state.pop("last_purchase_notice", None)
    if purchase_notice is not None:
        message = (
            f"Compra #{purchase_notice['id']} registrada; pendiente de recepción."
        )
        if purchase_notice["new_product_count"]:
            message += (
                f" Se agregaron {purchase_notice['new_product_count']} producto(s) al catálogo; "
                "sus existencias aumentarán al confirmar la recepción."
            )
        st.success(message)
    st.subheader("Historial de compras")
    purchases = api("GET", "/purchases")
    if purchases is not None:
        visible_purchases = filter_search_results(
            purchases,
            current_search(),
            ("id", "invoice_number", "supplier", "supplier_id", "status", "total", "created_at"),
        )
        if visible_purchases:
            st.dataframe(visible_purchases, hide_index=True)
        else:
            st.info("No se encontraron compras con esa búsqueda.")
        pending = [
            purchase for purchase in visible_purchases if purchase["status"] != "RECIBIDA"
        ]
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
                    request_confirmation(
                        "Confirmar recepción de compra",
                        "Al confirmar, estas unidades se sumarán al inventario.",
                        "receive_purchase",
                        {
                            "purchase_id": selected_id,
                            "idempotency_key": st.session_state[key_name],
                            "items": receipt_items,
                        },
                        confirm_label="Confirmar recepción",
                        details=[
                            {
                                "Producto": item["product"],
                                "Cantidad por recibir": (
                                    f"{item['pending_quantity']} "
                                    f"{str(item.get('unit') or 'UNIDAD').lower()}"
                                ),
                                "Costo unitario": money(item["unit_cost"]),
                            }
                            for item in detail["items"]
                            if item["pending_quantity"] > 0
                        ],
                    )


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
        quantity = Decimal(str(item["quantity"]))
        unit = str(item.get("unit") or "UNIDAD").lower()
        unit_price = Decimal(str(item.get("unit_price", item.get("unit_cost", 0))))
        line_total = Decimal(str(item.get("subtotal", unit_price * quantity)))
        tax_amount = Decimal(str(item.get("tax_amount", 0)))
        code = f"<small>{escape(str(item['code']))}</small>" if item.get("code") else ""
        rows.append(
            "<tr>"
            f"<td>{escape(str(item['product']))}{code}</td>"
            f"<td class='number'>{quantity:g} {escape(unit)}</td>"
            f"<td class='number'>{money(unit_price)}</td>"
            f"<td class='number'>{money(tax_amount)}</td>"
            f"<td class='number'>{money(line_total + tax_amount)}</td>"
            "</tr>"
        )
    totals = (
        f"<p><span>Subtotal</span><strong>{money(data['subtotal'])}</strong></p>"
        f"<p><span>IVA</span><strong>{money(data.get('tax_total', 0))}</strong></p>"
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
      <th class="number">Valor unitario</th><th class="number">IVA</th>
      <th class="number">Importe</th></tr></thead>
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


def render_sale_invoice(sale: dict, key_prefix: str) -> None:
    st.dataframe(
        [
            {
                "Código": item["code"],
                "Producto": item["product"],
                "Cantidad": f"{item['quantity']} {str(item.get('unit') or 'UNIDAD').lower()}",
                "Precio unitario": money(item["unit_price"]),
                "IVA": money(item.get("tax_amount", 0)),
                "Subtotal": money(
                    Decimal(str(item["subtotal"])) + Decimal(str(item.get("tax_amount", 0)))
                ),
            }
            for item in sale["items"]
        ],
        hide_index=True,
        width="stretch",
    )
    st.download_button(
        "Descargar factura de venta imprimible",
        invoice_document("venta", sale),
        file_name=f"factura-venta-{sale['id']}.html",
        mime="text/html",
        key=f"{key_prefix}-invoice-{sale['id']}",
    )


def invoices_page():
    page_header("Facturas", "Consulta y descarga facturas de ventas y compras")
    sales_tab, purchases_tab = st.tabs(["Facturas de venta", "Facturas de compra"])
    with sales_tab:
        sales = api("GET", "/sales")
        if sales is None:
            return
        sales = filter_search_results(
            sales,
            current_search(),
            (
                "id",
                "invoice_number",
                "customer",
                "created_at",
                "status",
                "payment_method",
                "total",
            ),
        )
        if not sales:
            st.info("No se encontraron facturas de venta con esa búsqueda.")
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
                render_sale_invoice(selected_sale, "selected-sale")
    with purchases_tab:
        purchases = api("GET", "/purchases")
        if purchases is None:
            return
        purchases = filter_search_results(
            purchases,
            current_search(),
            ("id", "invoice_number", "supplier", "supplier_id", "created_at", "status", "total"),
        )
        if not purchases:
            st.info("No se encontraron facturas de compra con esa búsqueda.")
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
                            "Cantidad": (
                                f"{item['quantity']} "
                                f"{str(item.get('unit') or 'UNIDAD').lower()}"
                            ),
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
    rows = filter_search_results(
        report["sales"],
        current_search(),
        ("id", "created_at", "total", "status", "payment_method"),
    )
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
    search = current_search()
    pending = api("GET", "/auth/requests")
    if pending is None:
        return
    pending = filter_search_results(pending, search, ("id", "full_name", "email", "role"))
    if not pending:
        st.info(
            "No se encontraron solicitudes con esa búsqueda."
            if search
            else "No hay solicitudes pendientes."
        )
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
            request_confirmation(
                "Aprobar solicitud",
                f"{person['full_name']} obtendrá acceso como {role_label(role).lower()}.",
                "approve_user",
                {"user_id": person["id"], "role": role},
                confirm_label="Aprobar cuenta",
                details=[
                    {
                        "Nombre": person["full_name"],
                        "Correo": person["email"],
                        "Rol asignado": role_label(role),
                    }
                ],
                danger=role == "ADMIN_TOTAL",
            )
        if reject_col.button("Rechazar", key=f"reject-{person['id']}"):
            request_confirmation(
                "Rechazar solicitud",
                f"La solicitud de {person['full_name']} será rechazada.",
                "reject_user",
                {"user_id": person["id"]},
                confirm_label="Rechazar solicitud",
                details=[{"Nombre": person["full_name"], "Correo": person["email"]}],
                danger=True,
            )
    st.subheader("Cuentas activas y suspendidas")
    users = api("GET", "/users")
    if users is not None:
        users = filter_search_results(
            users, search, ("id", "full_name", "email", "role", "status")
        )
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
                request_confirmation(
                    "Activar cuenta" if activate else "Desactivar cuenta",
                    (
                        f"{person['full_name']} podrá volver a iniciar sesión."
                        if activate
                        else f"{person['full_name']} perderá el acceso a la aplicación."
                    ),
                    "toggle_user",
                    {"user_id": person["id"], "active": activate},
                    confirm_label="Activar cuenta" if activate else "Desactivar cuenta",
                    details=[
                        {
                            "Usuario": person["full_name"],
                            "Estado actual": "Desactivado" if activate else "Activo",
                            "Nuevo estado": "Activo" if activate else "Desactivado",
                        }
                    ],
                    danger=not activate,
                )


def settings_page(user: dict):
    page_header("Configuración", "Administra el perfil y las preferencias de StockFlow")
    if user.get("role") != "ADMIN_TOTAL":
        st.error("Solo un administrador total puede acceder a la configuración.")
        return

    section = st.session_state.get("config_section")
    sections = [
        ("company", "Empresa", "Perfil e información del negocio", "▤"),
        ("inventory", "Inventario", "Umbrales y alertas de existencias", "▣"),
        ("users", "Usuarios", "Solicitudes, roles y accesos", "♙"),
        ("notifications", "Notificaciones", "Avisos por correo electrónico", "✉"),
        ("security", "Seguridad", "Políticas de acceso y contraseñas", "◇"),
        ("backups", "Respaldos", "Descargar una copia de los datos", "▤"),
    ]
    search = current_search().casefold()
    matching_sections = [
        item for item in sections if search in f"{item[1]} {item[2]}".casefold()
    ] if search else sections
    if section and search:
        st.caption("Coincidencias en las opciones de configuración")
        if matching_sections:
            for key, title, _, _ in matching_sections:
                if st.button(f"Abrir {title.lower()}", key=f"settings-search-{key}"):
                    st.session_state.config_section = key
                    st.rerun()
        else:
            st.info("No se encontraron opciones de configuración con esa búsqueda.")
    if not section:
        sections = matching_sections
        if not sections:
            st.info("No se encontraron opciones de configuración con esa búsqueda.")
            return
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
            submitted = st.form_submit_button(
                "Guardar perfil", type="primary", width="stretch"
            )
        if submitted:
            new_settings = {
                **config,
                "company_name": company_name,
                "tax_id": tax_id or None,
                "phone": phone or None,
                "email": email or None,
                "address": address or None,
            }
            request_confirmation(
                "Guardar perfil de empresa",
                "Se actualizará la información del negocio utilizada en la aplicación.",
                "save_settings",
                {
                    "data": new_settings,
                    "notice": "Perfil de empresa guardado.",
                },
                confirm_label="Guardar perfil",
                details=setting_changes(
                    config,
                    new_settings,
                    {
                        "company_name": "Nombre del negocio",
                        "tax_id": "Identificación fiscal",
                        "phone": "Teléfono",
                        "email": "Correo del negocio",
                        "address": "Dirección",
                    },
                ),
            )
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
            submitted = st.form_submit_button(
                "Guardar inventario", type="primary", width="stretch"
            )
        if submitted:
            new_settings = {**config, "low_stock_threshold": threshold}
            request_confirmation(
                "Guardar umbral de inventario",
                "Este cambio ajustará cuándo se generan avisos de existencias bajas.",
                "save_settings",
                {
                    "data": new_settings,
                    "notice": "Umbral de inventario guardado.",
                },
                confirm_label="Guardar umbral",
                details=setting_changes(
                    config,
                    new_settings,
                    {"low_stock_threshold": "Umbral de existencias bajas"},
                ),
            )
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
            submitted = st.form_submit_button(
                "Guardar notificaciones", type="primary", width="stretch"
            )
        if submitted:
            new_settings = {
                **config,
                "notification_email": recipient or None,
                "notify_low_stock": notify_low_stock,
                "notify_pending_users": notify_pending_users,
            }
            request_confirmation(
                "Guardar notificaciones",
                "Se actualizarán las preferencias de avisos por correo electrónico.",
                "save_settings",
                {
                    "data": new_settings,
                    "notice": "Preferencias de notificación guardadas.",
                },
                confirm_label="Guardar notificaciones",
                details=setting_changes(
                    config,
                    new_settings,
                    {
                        "notification_email": "Correo destinatario",
                        "notify_low_stock": "Avisos de existencias bajas",
                        "notify_pending_users": "Avisos de solicitudes de acceso",
                    },
                ),
            )
    elif section == "security":
        page_header("Seguridad", "Políticas activas para acceso y recuperación")
        cols = st.columns(3)
        cols[0].metric(
            "Cierre por inactividad", f"{config['session_idle_timeout_minutes']} min"
        )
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


def setting_changes(
    current: dict, updated: dict, labels: dict[str, str]
) -> list[dict[str, str]]:
    changes = []
    for key, label in labels.items():
        old_value = current.get(key)
        new_value = updated.get(key)
        if old_value != new_value:
            changes.append(
                {
                    "Configuración": label,
                    "Valor actual": str(old_value if old_value is not None else "—"),
                    "Nuevo valor": str(new_value if new_value is not None else "—"),
                }
            )
    return changes


def complete_action(message: str) -> None:
    st.session_state.action_notice = message
    st.rerun()


def request_confirmation(
    title: str,
    message: str,
    action: str,
    payload: dict,
    *,
    confirm_label: str,
    details: list[dict] | None = None,
    danger: bool = False,
) -> None:
    st.session_state.pending_confirmation = {
        "title": title,
        "message": message,
        "action": action,
        "payload": payload,
        "confirm_label": confirm_label,
        "details": details or [],
        "danger": danger,
    }
    st.rerun()


def execute_confirmation(action: str, payload: dict) -> tuple[bool, str]:
    if action == "create_sale":
        result = api(
            "POST",
            "/sales",
            headers={"Idempotency-Key": payload["idempotency_key"]},
            json=payload["data"],
        )
        if result is None:
            return False, ""
        st.session_state.last_sale_invoice_id = result["id"]
        st.session_state.sale_idempotency_key = str(uuid.uuid4())
        reset_product_lines("sale")
        return True, "Venta exitosa. La factura incluye todos los productos vendidos."
    if action == "cancel_sale":
        result = api("POST", f"/sales/{payload['sale_id']}/cancel")
        if result is None:
            return False, ""
        return True, "Venta cancelada con éxito y existencias devueltas al inventario."
    if action == "inventory_movement":
        result = api("POST", "/inventory/movements", json=payload)
        if result is None:
            return False, ""
        if payload["movement_type"] == "ENTRADA":
            return True, "Producto agregado al inventario con éxito."
        return True, "Existencias del inventario actualizadas con éxito."
    if action == "receive_purchase":
        purchase_id = payload["purchase_id"]
        result = api(
            "POST",
            f"/purchases/{purchase_id}/receive",
            headers={"Idempotency-Key": payload["idempotency_key"]},
            json={"items": payload["items"]},
        )
        if result is None:
            return False, ""
        st.session_state[f"receipt-key-{purchase_id}"] = str(uuid.uuid4())
        return True, "Compra recibida con éxito; el inventario fue actualizado."
    if action == "update_directory_record":
        result = api(
            "PUT",
            f"{payload['path']}/{payload['record_id']}",
            json=payload["data"],
        )
        if result is None:
            return False, ""
        st.session_state.pop("directory_edit", None)
        return True, payload["notice"]
    if action == "archive_product":
        result = api("DELETE", f"/products/{payload['product_id']}")
        if result is None:
            return False, ""
        return True, "Producto retirado; existencias ajustadas y se conserva el historial."
    if action == "update_product":
        result = api(
            "PUT",
            f"/products/{payload['product_id']}",
            json=payload["data"],
        )
        if result is None:
            return False, ""
        st.session_state.pop("product_edit_id", None)
        return True, payload.get("notice", "Producto editado con éxito.")
    if action == "approve_user":
        result = api(
            "POST",
            f"/auth/requests/{payload['user_id']}/approve",
            json={"role": payload["role"]},
        )
        if result is None:
            return False, ""
        return True, "Cuenta aprobada con éxito."
    if action == "reject_user":
        result = api("POST", f"/auth/requests/{payload['user_id']}/reject")
        if result is None:
            return False, ""
        return True, "Solicitud de acceso rechazada con éxito."
    if action == "toggle_user":
        result = api(
            "PATCH",
            f"/users/{payload['user_id']}/status",
            params={"active": payload["active"]},
        )
        if result is None:
            return False, ""
        return (
            True,
            "Cuenta activada con éxito."
            if payload["active"]
            else "Cuenta desactivada con éxito.",
        )
    if action == "save_settings":
        result = api("PUT", "/settings", json=payload["data"])
        if result is None:
            return False, ""
        return True, payload["notice"]
    raise ValueError(f"Acción de confirmación desconocida: {action}")


@st.dialog("Confirmar acción", dismissible=False)
def confirmation_dialog() -> None:
    pending = st.session_state.get("pending_confirmation")
    if not pending:
        return
    st.subheader(pending["title"])
    if pending["danger"]:
        st.warning(pending["message"])
    else:
        st.info(pending["message"])
    if pending["details"]:
        st.dataframe(pending["details"], hide_index=True, width="stretch")
    cancel_col, confirm_col = st.columns(2)
    if cancel_col.button("Volver", key="cancel-pending-confirmation", width="stretch"):
        st.session_state.pop("pending_confirmation", None)
        st.rerun()
    if confirm_col.button(
        pending["confirm_label"],
        key="submit-pending-confirmation",
        type="primary",
        width="stretch",
    ):
        succeeded, notice = execute_confirmation(pending["action"], pending["payload"])
        if succeeded:
            st.session_state.action_notice = notice
            st.session_state.pop("pending_confirmation", None)
            st.rerun()


@st.dialog("Mi perfil", width="large", icon=":material/account_circle:")
def profile_dialog() -> None:
    profile = api("GET", "/auth/me")
    if not profile:
        return

    photo_column, details_column = st.columns([1, 2])
    with photo_column:
        if profile.get("profile_image_available"):
            photo = api_binary("/auth/me/image")
            if photo is not None:
                st.image(photo, width=160, alt=f"Foto de perfil de {profile['full_name']}")
        else:
            st.info("Todavía no tienes una foto de perfil.")
    with details_column:
        st.markdown(f"**Correo:** {profile['email']}")
        st.markdown(f"**Rol:** {role_label(profile['role'])}")
        st.markdown(f"**Estado:** {profile['status']}")
        with st.form("profile-details"):
            full_name = st.text_input(
                required_label("Nombre completo"),
                value=profile["full_name"],
                max_chars=160,
            )
            if st.form_submit_button(
                "Guardar nombre", type="primary", width="stretch"
            ):
                updated_profile = api(
                    "PATCH",
                    "/auth/me",
                    json={"full_name": full_name.strip()},
                )
                if updated_profile:
                    st.session_state.user = updated_profile
                    complete_action("Perfil actualizado con éxito.")

        photo = st.file_uploader(
            "Foto de perfil (JPG, PNG o WebP; máximo 5 MB)",
            type=["jpg", "jpeg", "png", "webp"],
            max_upload_size=5,
            key="profile-image-upload",
        )
        if st.button(
            "Guardar foto de perfil",
            type="primary",
            disabled=photo is None,
            key="save-profile-image",
        ):
            result = api(
                "POST",
                "/auth/me/image",
                content=photo.getvalue(),
                headers={"Content-Type": photo.type or "application/octet-stream"},
            )
            if result:
                st.session_state.user = {
                    **st.session_state.user,
                    "profile_image_available": True,
                }
                complete_action("Foto de perfil guardada con éxito.")


def main():
    if not initialize_authentication():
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
            [label for _, label in nav_items],
            format_func=lambda label: next(
                f"{icon} {name}" for icon, name in nav_items if name == label
            ),
            label_visibility="collapsed",
        )
        st.divider()
        if selected == "Dashboard":
            st.caption(
                f"{user.get('full_name', 'Usuario')} · {role_label(user.get('role', ''))}"
            )
        if st.button("Cerrar sesión", width="stretch"):
            if api("POST", "/auth/logout") is not None:
                clear_authentication()
    page = selected
    placeholders = {
        "Dashboard": "Buscar productos por nombre o código",
        "Inventario": "Buscar productos en el inventario",
        "Productos": "Buscar productos por nombre o código",
        "Compras": "Buscar compras por proveedor, factura o estado",
        "Ventas": "Buscar ventas por cliente, factura o estado",
        "Proveedores": "Buscar proveedores por nombre o identificación",
        "Clientes": "Buscar clientes por nombre o identificación",
        "Facturas": "Buscar facturas por número, cliente o proveedor",
        "Movimientos de inventario": "Buscar movimientos por producto, tipo o motivo",
        "Reportes y estadísticas": "Buscar ventas en los reportes",
        "Usuarios y permisos": "Buscar usuarios por nombre o correo",
        "Configuración": "Buscar opciones de configuración",
    }
    search_key = f"header-search-{page}"
    if page == "Dashboard":
        header_columns = st.columns(
            [4, 1.2, 2.5] if is_admin else [4, 2.5],
            vertical_alignment="center",
        )
        search_col = header_columns[0]
    else:
        search_col = st.container()
        header_columns = []
    with search_col:
        st.session_state.page_search = st.text_input(
            "Búsqueda rápida",
            placeholder=placeholders.get(page, "Buscar en esta sección"),
            key=search_key,
            label_visibility="collapsed",
            width="stretch",
        )

    profile_clicked = False
    if page == "Dashboard":
        if is_admin:
            with header_columns[1]:
                notification_bell()
        profile_column = header_columns[-1]
        with profile_column:
            avatar_column, name_column = st.columns([1, 4], vertical_alignment="center")
            initials = "".join(
                part[0] for part in user.get("full_name", "U").split()[:2]
            ).upper()
            profile_image = (
                api_binary("/auth/me/image")
                if user.get("profile_image_available")
                else None
            )
            if profile_image:
                encoded_image = base64.b64encode(profile_image).decode("ascii")
                st.markdown(
                    f"""
                    <style>
                    .st-key-open-profile-avatar button {{
                      color:transparent;
                      background-color:transparent;
                      background-image:url("data:image/webp;base64,{encoded_image}");
                      background-size:cover;
                      background-position:center;
                    }}
                    </style>
                    """,
                    unsafe_allow_html=True,
                )
            profile_clicked = avatar_column.button(
                "Foto de perfil" if profile_image else (initials or "U"),
                key="open-profile-avatar",
                help="Abrir mi perfil",
                type="tertiary",
            )
            name_column.markdown(
                f"<div class='profile-name'>{escape(user.get('full_name', 'Usuario'))}</div>",
                unsafe_allow_html=True,
            )
            name_column.caption(role_label(user.get("role", "")))
    if profile_clicked:
        profile_dialog()
    if not is_admin and page in {
        "Usuarios y permisos",
        "Configuración",
        "Reportes y estadísticas",
    }:
        st.error("Solo un administrador total puede acceder a esta sección.")
        return
    notice = st.session_state.pop("action_notice", None)
    if notice:
        st.success(notice)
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
    if st.session_state.get("pending_confirmation"):
        confirmation_dialog()


main()
