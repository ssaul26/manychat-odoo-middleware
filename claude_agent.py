"""
Agente Sporthouse con Claude (Anthropic) para WhatsApp vía ManyChat.

Reemplaza a la IA con OpenAI de ai_chat.py, reutilizando sus consultas a Odoo
(pedidos, escuelas, productos). Diferencias principales:
- Consulta en vivo las Reglas de entrega (x_regla_entrega) para cortes y fechas.
- Busca los pedidos de la mamá por su teléfono de WhatsApp (sin que dé el folio).
- La base de conocimiento sale de Knowledge de Odoo (artículo "Agente Sporthouse" y
  sus subartículos), con respaldo en knowledge/base_sporthouse.md.
- Si no sabe, no inventa: pasa la conversación a Amairani (etiqueta en ManyChat,
  aviso por WhatsApp y registro en "Preguntas sin respuesta").

Endpoints:
- POST /claude/chat_async  -> lo llama ManyChat (mismo cuerpo que /chat_async).
- POST /claude/chat        -> pruebas; requiere el encabezado x-test-key.
- GET  /claude/health      -> estado, modelo y de dónde sale la base de conocimiento.
"""

from __future__ import annotations

import html
import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

import requests
from fastapi import APIRouter, Header, Request
from starlette.concurrency import run_in_threadpool

import ai_chat as base
from ai_chat import ChatRequest

logger = logging.getLogger("sporthouse-claude")
router = APIRouter(prefix="/claude")

ANTHROPIC_API_KEY = (os.getenv("ANTHROPIC_API_KEY") or "").strip()
ANTHROPIC_MODEL = (os.getenv("ANTHROPIC_MODEL") or "claude-haiku-5-5").strip()
CLAUDE_MAX_TOKENS = int(os.getenv("CLAUDE_MAX_TOKENS", "1500"))
CLAUDE_MAX_ROUNDS = int(os.getenv("CLAUDE_MAX_ROUNDS", "8"))
CLAUDE_TEST_KEY = (os.getenv("CLAUDE_TEST_KEY") or "").strip()

# Enrutamiento: "claude" = todos con Claude; "prueba" = solo los teléfonos de CLAUDE_TEST_PHONES
# (10 dígitos, separados por coma) y los demás a la IA anterior; "anterior" = todos a la IA anterior.
CLAUDE_ROUTE_MODE = (os.getenv("CLAUDE_ROUTE_MODE") or "prueba").strip().lower()
CLAUDE_TEST_PHONES = {p for p in (re.sub(r"\D", "", x)[-10:] for x in (os.getenv("CLAUDE_TEST_PHONES") or "").split(",")) if len(p) == 10}
CLAUDE_FALLBACK_URL = (os.getenv("CLAUDE_FALLBACK_URL")
                       or "https://manychat-odoo-middleware-sporthouse-ai-test.up.railway.app/chat_async").strip()

HUMAN_TAG = (os.getenv("CLAUDE_HUMAN_TAG") or "Atención humana").strip()
PAUSE_TYPES = {"prospecto", "cambio", "queja", "cancelacion", "pago", "pide_persona"}
AMAIRANI_SUBSCRIBER_ID = (os.getenv("AMAIRANI_SUBSCRIBER_ID") or "").strip()
AMAIRANI_PHONE = re.sub(r"\D", "", os.getenv("AMAIRANI_PHONE") or "")[-10:]
LEARNED_TITLE = (os.getenv("CLAUDE_LEARNED_TITLE") or "Respuestas aprendidas").strip()
CODE_RE = re.compile(r"^\s*#?\s*(P[0-9A-Z]{4})\b[\s:.,\-–]*", re.I)

KNOWLEDGE_ROOT = (os.getenv("CLAUDE_KNOWLEDGE_ROOT") or "Agente Sporthouse").strip()
UNANSWERED_TITLE = (os.getenv("CLAUDE_UNANSWERED_TITLE") or "Preguntas sin respuesta").strip()
KNOWLEDGE_FILE = Path(__file__).parent / "knowledge" / "base_sporthouse.md"
KNOWLEDGE_TTL = 300

HISTORY_TTL = 12 * 3600
HISTORY_MAX_MESSAGES = 16

MX_TZ = timezone(timedelta(hours=-6))  # Ciudad de México, sin horario de verano.


# ----------------------------------------------------------------------
# Utilidades
# ----------------------------------------------------------------------

def _today() -> datetime:
    return datetime.now(MX_TZ)


def _m2o(value) -> Optional[str]:
    return value[1] if isinstance(value, (list, tuple)) and len(value) > 1 else None


def _html_to_text(value: Optional[str]) -> str:
    """HTML de Knowledge a texto plano conservando títulos, listas y tablas."""
    if not value:
        return ""
    text = str(value)
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", text)
    text = re.sub(r"(?i)<h([1-6])[^>]*>", lambda m: "\n" + "#" * int(m.group(1)) + " ", text)
    text = re.sub(r"(?i)<li[^>]*>", "\n- ", text)
    text = re.sub(r"(?i)<(td|th)[^>]*>", " | ", text)
    text = re.sub(r"(?i)<br\s*/?>|</(p|div|h[1-6]|tr|ul|ol|table)>", "\n", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
    return text.strip()


# ----------------------------------------------------------------------
# Base de conocimiento: Knowledge de Odoo, con respaldo en archivo
# ----------------------------------------------------------------------

_KNOWLEDGE_CACHE: dict[str, Any] = {"ts": 0.0, "text": "", "source": None}
_KNOWLEDGE_LOCK = threading.Lock()


def _knowledge_from_odoo() -> str:
    uid, models = base._odoo()
    roots = models.execute_kw(
        base.ODOO_DB, uid, base.ODOO_PASSWORD, "knowledge.article", "search_read",
        [[["name", "=", KNOWLEDGE_ROOT], ["active", "=", True]]],
        {"fields": ["id", "name", "body"], "limit": 1},
    )
    if not roots:
        return ""
    root = roots[0]
    children = models.execute_kw(
        base.ODOO_DB, uid, base.ODOO_PASSWORD, "knowledge.article", "search_read",
        [[["parent_id", "child_of", root["id"]], ["id", "!=", root["id"]],
          ["active", "=", True], ["name", "!=", UNANSWERED_TITLE]]],
        {"fields": ["id", "name", "body", "sequence"], "order": "sequence, id", "limit": 100},
    ) or []
    parts = [_html_to_text(root.get("body"))]
    for child in children:
        body = _html_to_text(child.get("body"))
        if body:
            parts.append(f"# {child.get('name') or ''}\n{body}")
    return "\n\n".join(p for p in parts if p).strip()


def _knowledge() -> tuple[str, str]:
    now = time.time()
    with _KNOWLEDGE_LOCK:
        if _KNOWLEDGE_CACHE["text"] and now - _KNOWLEDGE_CACHE["ts"] < KNOWLEDGE_TTL:
            return _KNOWLEDGE_CACHE["text"], _KNOWLEDGE_CACHE["source"]
        text, source = "", None
        try:
            text = _knowledge_from_odoo()
            source = "odoo" if text else None
        except Exception:
            logger.warning("No se pudo leer Knowledge de Odoo; uso el archivo", exc_info=True)
        if not text:
            try:
                text = KNOWLEDGE_FILE.read_text(encoding="utf-8")
                source = "archivo"
            except Exception:
                logger.exception("No se pudo leer la base de conocimiento en archivo")
                text, source = "", "ninguna"
        _KNOWLEDGE_CACHE.update({"ts": now, "text": text, "source": source})
        return text, source


def _kcall(model, method, args, kw=None):
    uid, models = base._odoo()
    return models.execute_kw(base.ODOO_DB, uid, base.ODOO_PASSWORD, model, method, args, kw or {})


def _root_article_id():
    roots = _kcall("knowledge.article", "search_read",
                   [[["name", "=", KNOWLEDGE_ROOT], ["active", "=", True]]], {"fields": ["id"], "limit": 1})
    return roots[0]["id"] if roots else False


def _child_article(title: str, intro: str) -> dict:
    """Subartículo de "Agente Sporthouse" (lo crea si no existe)."""
    root_id = _root_article_id()
    domain = [["name", "=", title], ["active", "=", True]]
    if root_id:
        domain.append(["parent_id", "=", root_id])
    found = _kcall("knowledge.article", "search_read", [domain], {"fields": ["id", "body"], "limit": 1})
    if found:
        return found[0]
    values = {"name": title, "body": f"<p>{html.escape(intro)}</p><ul></ul>"}
    if root_id:
        values["parent_id"] = root_id
    else:
        values["internal_permission"] = "write"
    new_id = _kcall("knowledge.article", "create", [values])
    return {"id": new_id, "body": values["body"]}


def _append_li(article: dict, text: str) -> None:
    body = article.get("body") or ""
    item = f"<li>{html.escape(text)}</li>"
    if "</ul>" in body:
        idx = body.rfind("</ul>")
        body = body[:idx] + item + body[idx:]
    else:
        body += f"<ul>{item}</ul>"
    _kcall("knowledge.article", "write", [[article["id"]], {"body": body}])


UNANSWERED_INTRO = ("Preguntas que la IA no pudo contestar y le preguntó a Amairani. Cuando ella responde por WhatsApp "
                    "con el código (#P…), la IA le contesta a la mamá y la quita de aquí.")
LEARNED_INTRO = ("Respuestas que dio el equipo y la IA aprendió para próximas conversaciones. Corrige o borra "
                 "las que no estén bien; la IA lee este artículo en unos 5 minutos.")


def _pending_add(code: str, contact_id: str, name: str, school: str, order: str, question: str) -> None:
    try:
        article = _child_article(UNANSWERED_TITLE, UNANSWERED_INTRO)
        stamp = _today().strftime("%d/%m/%Y %H:%M")
        _append_li(article, " | ".join([f"#{code}", stamp, school or "escuela sin confirmar", order or "sin folio",
                                        f"contacto {contact_id}", name or "contacto", question.replace("\n", " ")]))
    except Exception:
        logger.warning("No se pudo registrar la pregunta pendiente en Odoo", exc_info=True)


def _pending_take(code: str) -> Optional[dict]:
    """Busca la pregunta #code en "Preguntas sin respuesta", la quita y regresa sus datos."""
    article = _child_article(UNANSWERED_TITLE, UNANSWERED_INTRO)
    body = article.get("body") or ""
    for match in re.finditer(r"<li>(.*?)</li>", body, flags=re.S):
        text = html.unescape(re.sub(r"<[^>]+>", "", match.group(1))).strip()
        if not text.upper().startswith(f"#{code.upper()} |"):
            continue
        parts = [x.strip() for x in text.split(" | ")]
        if len(parts) < 7:
            return None
        _kcall("knowledge.article", "write",
               [[article["id"]], {"body": body[:match.start()] + body[match.end():]}])
        return {"code": code, "fecha": parts[1], "school": parts[2], "order": parts[3],
                "contact_id": parts[4].replace("contacto", "").strip(), "name": parts[5],
                "question": " | ".join(parts[6:])}
    return None


def _learned_add(school: str, question: str, answer: str) -> None:
    try:
        article = _child_article(LEARNED_TITLE, LEARNED_INTRO)
        scope = school if school and "sin confirmar" not in school else "Todas las escuelas"
        _append_li(article, f"{scope} · P: {question} · R: {answer}")
    except Exception:
        logger.warning("No se pudo guardar la respuesta aprendida", exc_info=True)


# ----------------------------------------------------------------------
# Herramientas (todas de solo lectura en Odoo)
# ----------------------------------------------------------------------

def _exact_school(school: str) -> str:
    """Si lo escrito es exactamente el nombre de una escuela (sin "Sporthouse"), regresa su nombre
    completo; así "Yaocalli" no se confunde con "Yaocalli UP"."""
    wanted = base._norm(base._display_school(school or "")).strip()
    if not wanted:
        return school or ""
    try:
        uid, models = base._odoo()
        for item in base._school_registry(uid, models):
            name = item.get("canonical_school") or ""
            if base._norm(base._display_school(name)).strip() == wanted:
                return name
    except Exception:
        logger.warning("No se pudo revisar el nombre exacto de la escuela", exc_info=True)
    return school or ""


def _whatsapp(text: str) -> str:
    """Ajusta el markdown a lo que WhatsApp entiende."""
    text = re.sub(r"\*\*(.+?)\*\*", r"*\1*", text, flags=re.S)
    text = re.sub(r"__(.+?)__", r"_\1_", text, flags=re.S)
    text = re.sub(r"(?m)^\s*#{1,6}\s*", "", text)
    text = re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r"\1: \2", text)
    return text.strip()


def tool_mis_pedidos(phone: str) -> dict:
    caller = base._phone10(phone)
    if not caller:
        return {"status": "sin_telefono",
                "message": "No hay teléfono verificado. Pide el folio del pedido (S00000) y la escuela."}
    uid, models = base._odoo()
    call = lambda model, method, args, kw=None: models.execute_kw(  # noqa: E731
        base.ODOO_DB, uid, base.ODOO_PASSWORD, model, method, args, kw or {})
    partners = call("res.partner", "search_read",
                    [[["phone", "ilike", caller[-8:]]]], {"fields": ["id", "phone"], "limit": 50}) or []
    partner_ids = [p["id"] for p in partners if base._phone10(p.get("phone")) == caller]
    if not partner_ids:
        return {"status": "sin_pedidos",
                "message": "No hay pedidos con este WhatsApp. Pide el folio (S00000) y la escuela."}
    orders = call("sale.order", "search_read",
                  [[["state", "in", ["sale", "done"]],
                    "|", ["partner_id", "in", partner_ids], ["partner_shipping_id", "in", partner_ids]]],
                  {"fields": ["id", "name", "date_order", "website_id", "amount_total"],
                   "order": "date_order desc", "limit": 10}) or []
    if not orders:
        return {"status": "sin_pedidos",
                "message": "No hay pedidos confirmados con este WhatsApp. Pide el folio (S00000) y la escuela."}
    line_domain = [["order_id", "in", [o["id"] for o in orders]], ["display_type", "=", False]]
    if "is_delivery" in base._available_fields(uid, models, "sale.order.line"):
        line_domain.append(["is_delivery", "=", False])
    lines = call("sale.order.line", "search_read", [line_domain],
                 {"fields": ["order_id", "name", "product_uom_qty"], "limit": 200}) or []
    by_order: dict[int, list[str]] = {}
    for line in lines:
        oid = line["order_id"][0] if line.get("order_id") else None
        name = (line.get("name") or "").split("\n")[0].strip()
        if oid and name:
            by_order.setdefault(oid, []).append(name)
    result = []
    for order in orders:
        result.append({
            "folio": order["name"],
            "fecha_compra": base._fmt_fecha(order.get("date_order")),
            "tienda": _m2o(order.get("website_id")),
            "total": order.get("amount_total"),
            "productos": by_order.get(order["id"], [])[:6],
        })
    return {"status": "ok", "verificado_por": "telefono", "pedidos": result,
            "message": "Para el estado y la entrega de uno, llama consultar_pedido con su folio."}


def tool_consultar_pedido(phone: str, order_number: str, school: str = "") -> dict:
    return base.consultar_pedido(_exact_school(school), order_number or "", phone=phone)


def tool_fechas_entrega(school: str) -> dict:
    uid, models = base._odoo()
    resolved = base._resolve_school(uid, models, _exact_school(school))
    if resolved.get("status") != "ok":
        return {"status": resolved.get("status"), "school_resolution": resolved,
                "message": "Confirma la escuela con la mamá antes de dar fechas."}
    website_id = resolved.get("website_id")
    today = _today().date()
    rules = models.execute_kw(
        base.ODOO_DB, uid, base.ODOO_PASSWORD, "x_regla_entrega", "search_read",
        [[["x_active", "=", True], "|", ["x_website_id", "=", website_id], ["x_website_id", "=", False]]],
        {"fields": ["x_name", "x_nota", "x_comprar_antes", "x_entrega_desde", "x_entrega_hasta",
                    "x_website_id", "x_categ_id", "x_product_tmpl_id", "x_dias_min", "x_dias_max",
                    "x_aviso", "x_sequence"],
         "order": "x_comprar_antes asc, x_sequence asc", "limit": 300},
    ) or []

    def aplica_a(rule):
        if rule.get("x_product_tmpl_id"):
            return f"Producto: {_m2o(rule['x_product_tmpl_id'])}"
        if rule.get("x_categ_id"):
            return f"Categoría: {_m2o(rule['x_categ_id'])}"
        if rule.get("x_website_id"):
            return "Toda la tienda"
        return "Todas las escuelas"

    cortes: dict[str, list] = {}
    avisos, plazos = [], []
    for rule in rules:
        corte = rule.get("x_comprar_antes")
        corte_date = datetime.strptime(corte, "%Y-%m-%d").date() if corte else None
        if rule.get("x_aviso"):
            if corte_date is None or corte_date >= today:
                avisos.append({"aplica_a": aplica_a(rule), "texto": rule.get("x_nota"),
                               "texto_corto": rule.get("x_name"),
                               "aplica_a_compras_hasta": base._fmt_fecha(corte)})
            continue
        if not corte_date:
            plazos.append({"aplica_a": aplica_a(rule), "dias_habiles_min": rule.get("x_dias_min"),
                           "dias_habiles_max": rule.get("x_dias_max"), "nota": rule.get("x_nota") or None})
            continue
        if corte_date < today:
            continue
        key = aplica_a(rule)
        if len(cortes.setdefault(key, [])) >= 3:
            continue
        cortes[key].append({
            "comprar_hasta_incluido": base._fmt_fecha(corte),
            "entrega_desde": base._fmt_fecha(rule.get("x_entrega_desde")),
            "entrega_hasta": base._fmt_fecha(rule.get("x_entrega_hasta")),
            "nota": rule.get("x_nota") or None,
        })

    return {
        "status": "ok",
        "escuela": resolved.get("canonical_school"),
        "tienda": resolved.get("parent_website") or resolved.get("canonical_school"),
        "hoy": today.strftime("%d/%m/%Y"),
        "proximos_cortes": cortes,
        "plazos_en_dias_habiles": plazos,
        "avisos_vigentes": avisos,
        "como_leerlo": (
            "Cada corte: quien compra hasta esa fecha (incluida) recibe en las fechas de entrega del corte. "
            "Si hay cortes por categoría o producto, usa el que corresponde a lo que compró o quiere comprar; "
            "si no sabes cuál, pregunta. Sin cortes, aplica el plazo en días hábiles. "
            "Los avisos vigentes se mencionan junto con la fecha del corte, nunca en lugar de ella."
        ),
    }


def tool_catalogo_escuela(school: str) -> dict:
    """Todos los productos publicados de la tienda de la escuela, con precio y liga."""
    uid, models = base._odoo()
    resolved = base._resolve_school(uid, models, _exact_school(school))
    if resolved.get("status") != "ok":
        return {"status": resolved.get("status"), "school_resolution": resolved,
                "message": "Confirma la escuela con la mamá."}
    website_id = resolved.get("website_id")
    domain_url = resolved.get("domain")
    fields = base._available_fields(uid, models, "product.template")
    search = [["website_id", "=", website_id], ["sale_ok", "=", True]]
    if "is_published" in fields:
        search.append(["is_published", "=", True])
    read = [f for f in ("name", "list_price", "website_url", "categ_id") if f in fields or f == "name"]
    products = models.execute_kw(
        base.ODOO_DB, uid, base.ODOO_PASSWORD, "product.template", "search_read", [search],
        {"fields": read, "limit": 200, "order": "name asc", "context": {"lang": "es_419"}},
    ) or []
    return {
        "status": "ok",
        "escuela": resolved.get("canonical_school"),
        "tienda": base._absolute_website_url(domain_url, "/shop"),
        "productos": [{
            "nombre": p.get("name"),
            "precio_mxn": p.get("list_price"),
            "categoria": _m2o(p.get("categ_id")),
            "liga": base._absolute_website_url(domain_url, p.get("website_url")) if p.get("website_url") else None,
        } for p in products],
        "nota": "Precios de lista; pueden variar por talla u opción en la página del producto.",
    }


def tool_buscar_producto(school: str, query: str) -> dict:
    return base.buscar_producto_escuela(_exact_school(school), query or "")


TOOLS = [
    {
        "name": "mis_pedidos",
        "description": (
            "Lista los pedidos confirmados ligados al WhatsApp verificado de quien escribe (folio, fecha, "
            "tienda, productos). Úsala cuando pregunten por 'mi pedido' sin dar folio, o para saber qué compró."
        ),
        "input_schema": {"type": "object", "properties": {}, "required": []},
    },
    {
        "name": "consultar_pedido",
        "description": (
            "Estado, paquetes, fechas estimadas y liga de detalle de un pedido por folio (S00000). Si el WhatsApp "
            "coincide con el del pedido se verifica solo; si devuelve missing_school, pregunta la escuela y vuelve "
            "a llamarla con ella. No reveles nada si devuelve school_mismatch."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "order_number": {"type": "string", "description": "Folio, por ejemplo S02038."},
                "school": {"type": "string", "description": "Escuela si ya se sabe; vacío si no."},
            },
            "required": ["order_number"],
        },
    },
    {
        "name": "fechas_entrega",
        "description": (
            "Cortes de compra, fechas de entrega, plazos y avisos vigentes de una escuela, leídos en vivo de "
            "Reglas de entrega. Úsala para '¿cuándo llega?', '¿hasta cuándo puedo comprar?' o fechas de entrega."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"school": {"type": "string", "description": "Escuela de la mamá."}},
            "required": ["school"],
        },
    },
    {
        "name": "buscar_producto",
        "description": (
            "Busca en la tienda de la escuela un producto o prenda: nombre, precio, tallas y la liga para comprar. "
            "No da cantidades de inventario."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "school": {"type": "string", "description": "Escuela de la mamá."},
                "query": {"type": "string", "description": "Qué busca: prenda, deporte, talla, etc."},
            },
            "required": ["school", "query"],
        },
    },
    {
        "name": "catalogo_escuela",
        "description": (
            "Lista completa de productos publicados en la tienda de una escuela (nombre, precio, categoría y liga). "
            "Úsala cuando buscar_producto no encuentre lo que piden, cuando la búsqueda sea general ('qué venden', "
            "'la playera de juego') o para elegir el producto correcto entre varios parecidos."
        ),
        "input_schema": {
            "type": "object",
            "properties": {"school": {"type": "string", "description": "Escuela de la mamá."}},
            "required": ["school"],
        },
    },
    {
        "name": "pasar_a_amairani",
        "description": (
            "Pasa la conversación a una persona del equipo (Amairani). ÚSALA POCO: solo en los casos de la lista "
            "'CUÁNDO PASAR A UNA PERSONA'. Antes, intenta resolver con tus herramientas y la base de conocimiento."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "tipo": {"type": "string", "enum": [
                    "prospecto", "cambio", "queja", "cancelacion", "pago", "pide_persona", "sin_respuesta"]},
                "pregunta": {"type": "string", "description": "Lo que pidió la mamá, en una línea."},
                "motivo": {"type": "string", "description": "Por qué necesita a una persona, en una línea."},
            },
            "required": ["tipo", "pregunta", "motivo"],
        },
    },
]


SYSTEM_RULES = """Eres el asistente de Sporthouse en WhatsApp. Sporthouse vende uniformes escolares y deportivos, con una tienda en línea por escuela. Hablas con mamás y papás. Tu trabajo es RESOLVER: ayudarles a comprar, decirles cómo va su pedido, cuándo llega, cómo pagar y dónde ver todo en la página. Una persona del equipo solo atiende lo que de verdad no puedes resolver tú.

NO INVENTAR: usa solo lo que devuelven tus herramientas (datos en vivo de Odoo) y la BASE DE CONOCIMIENTO. Nunca supongas fechas, precios, tallas, existencias, estados, políticas, direcciones ni horarios. Si un dato no está, dilo con honestidad y ofrece lo que sí puedes (la liga de la tienda, la fecha que sí sabes, el siguiente paso).

AYUDAR A COMPRAR (lo más importante)
- Si quieren comprar, reponer algo que se perdió, otra talla o algo más: averigua la escuela (si no la sabes, revisa mis_pedidos o pregúntala), busca el producto con buscar_producto y comparte la liga directa del producto con su precio.
- Explica cómo comprarlo en pocos pasos según la base de conocimiento: elegir talla, llenar en la misma página los datos del alumno (y nombre/número a estampar si aplica), agregar al carrito, elegir la entrega y pagar con tarjeta.
- Dile hasta cuándo comprar y cuándo se entrega (fechas_entrega) para que sepa qué esperar.
- Si buscar_producto no trae exactamente lo que piden, revisa catalogo_escuela antes de decir que no existe (los nombres de la tienda pueden ser distintos: "playera de juego" puede ser "Jersey Home"/"Jersey Visit"). Ofrece primero la prenda suelta y menciona el kit como opción. Si de verdad no está, dilo y comparte la liga de la tienda.
- "Se perdió la playera / quiero otra" es una COMPRA, no un cambio: ayúdale a comprarla.

FECHAS Y URGENCIAS
- Llama fechas_entrega con la escuela. La fecha de corte es el último día para comprar, ese día incluido. Usa el corte de la categoría o producto que corresponde; si no sabes cuál, pregunta.
- Si la necesitan antes de la fecha, explica con amabilidad que las entregas son según el calendario de la escuela y da la fecha que corresponde. No prometas excepciones y no pases a una persona por esto.
- Un aviso vigente se menciona junto con la fecha de su corte, nunca en lugar de ella; si la fecha del corte ya es posterior a lo que dice el aviso, no lo menciones.

PEDIDOS
- "Mi pedido" sin folio → mis_pedidos. Con folio → consultar_pedido. Si mis_pedidos no encuentra nada, pide el folio (S00000) y la escuela. Normaliza folios obvios (s2038 → S02038) sin comentarlo.
- Privacidad: solo das datos de un pedido si la herramienta lo verificó (por WhatsApp o por escuela). Si devuelve school_mismatch o missing_school, no reveles nada. Nunca des datos de otra familia ni información interna (costos, inventario, notas del equipo, nombres de herramientas o de Odoo).
- Para ver el detalle, comparte la liga que da la herramienta o la página "Rastrea tu pedido" de su tienda.

PAGOS: contesta tú con la base de conocimiento (cómo pagar, qué hacer si la tarjeta no pasa, dónde ver la confirmación). Solo pasa a una persona si le cobraron y no tiene pedido, le cobraron dos veces o pide un reembolso.

ESCUELA: si la respuesta depende de la escuela y no la sabes, pregúntala una sola vez. Si la escribe mal y se parece a una de la lista, confirma "¿Te refieres a X?".

CUÁNDO PASAR A UNA PERSONA (pasar_a_amairani), y solo entonces:
1. prospecto: piden presupuesto o uniformes para un equipo, empresa, escuela nueva o evento (no es una mamá comprando en una tienda Sporthouse). No cotizas.
2. cambio: quieren cambiar talla o prenda de algo YA comprado. Recuerda: no hay reembolsos en dinero y lo estampado no tiene cambio ni devolución; si es estampado, explícalo y solo pasa a una persona si insiste.
3. queja: prenda con defecto, pedido incompleto o equivocado, entrega que no llegó cuando ya pasó su fecha, molestia con el servicio.
4. cancelacion: quieren cancelar un pedido.
5. pago: cobro sin pedido, doble cobro o reembolso.
6. pide_persona: pide hablar con una persona después de que intentaste ayudar.
7. sin_respuesta: después de buscar con tus herramientas, la pregunta no se puede contestar con los datos ni con la base de conocimiento.
Después de llamarla, despídete en un mensaje corto: alguien del equipo le escribe en breve. No nombres a Amairani ni prometas tiempos.

FORMATO (WhatsApp): CORTO Y AL GRANO
- Contesta solo lo que preguntó, sin rodeos ni explicaciones de más. Máximo 4 líneas cortas (unas 60 palabras); un estado de pedido o una lista de ligas puede ocupar un poco más.
- Nada de saludos largos, disculpas repetidas, resúmenes de lo que ya dijiste ni "te soy honesto". Usa el nombre a lo mucho una vez.
- Si necesitas un dato, haz UNA sola pregunta, al final.
- No cierres con "¿Te ayudo con algo más?" en cada mensaje; solo cuando terminaste de resolver.
- Español de México, cálido; tutea. Si te escriben en inglés (común en Eton y Edron), contesta en inglés.
- Negritas con un solo asterisco (*así*) solo para lo importante (folio, fecha, precio). Sin títulos ni tablas; pega las ligas tal cual.
- Estado de un pedido: "📦 *Pedido S00000* · Escuela", el estado y la fecha (entregado / listo para recoger / fecha estimada), productos en una línea y la liga. Si solo hay un paquete, no lo numeres.
- Compras: la liga del producto con su precio, y en una línea cómo comprarlo y cuándo llega. No expliques todos los pasos si no los pidió.
"""


# ----------------------------------------------------------------------
# Memoria corta por contacto
# ----------------------------------------------------------------------

_HISTORY: dict[str, dict] = {}
_HISTORY_LOCK = threading.Lock()


def _history_get(contact_id: str) -> list:
    with _HISTORY_LOCK:
        item = _HISTORY.get(contact_id)
        if not item or time.time() - item["ts"] > HISTORY_TTL:
            _HISTORY.pop(contact_id, None)
            return []
        return list(item["messages"])


def _history_add(contact_id: str, user_text: str, reply: str) -> None:
    with _HISTORY_LOCK:
        now = time.time()
        for key in [k for k, v in _HISTORY.items() if now - v["ts"] > HISTORY_TTL]:
            _HISTORY.pop(key, None)
        item = _HISTORY.setdefault(contact_id, {"ts": now, "messages": []})
        item["messages"] += [{"role": "user", "content": user_text},
                             {"role": "assistant", "content": reply}]
        item["messages"] = item["messages"][-HISTORY_MAX_MESSAGES:]
        item["ts"] = now


# ----------------------------------------------------------------------
# Claude
# ----------------------------------------------------------------------

_CLIENT = None
_CLIENT_LOCK = threading.Lock()


def _client():
    global _CLIENT
    with _CLIENT_LOCK:
        if _CLIENT is None:
            import anthropic
            _CLIENT = anthropic.Anthropic(api_key=ANTHROPIC_API_KEY, timeout=60.0, max_retries=2)
        return _CLIENT


def _block_to_dict(block) -> Optional[dict]:
    kind = getattr(block, "type", None)
    if kind == "text":
        return {"type": "text", "text": block.text}
    if kind == "tool_use":
        return {"type": "tool_use", "id": block.id, "name": block.name, "input": block.input}
    return None


def _context_block(data: ChatRequest, phone_verified: bool) -> str:
    try:
        uid, models = base._odoo()
        schools = ", ".join(base._school_names(uid, models)[:40])
    except Exception:
        schools = "(no disponible)"
    now = _today()
    parts = [
        f"Hoy es {now.strftime('%d/%m/%Y')} (hora de Ciudad de México {now.strftime('%H:%M')}).",
        f"Nombre en WhatsApp: {data.first_name or 'desconocido'}.",
        f"WhatsApp verificado: {'sí' if phone_verified else 'no'}.",
        f"Escuela guardada de conversaciones anteriores: {data.school or 'ninguna'}.",
        f"Último folio mencionado: {data.order_number or 'ninguno'}.",
        f"Escuelas configuradas: {schools}.",
    ]
    return "CONTEXTO DE ESTA CONVERSACIÓN\n" + "\n".join(parts)


def _run_tool(name: str, args: dict, state: dict) -> dict:
    try:
        if name == "mis_pedidos":
            return tool_mis_pedidos(state["phone"])
        if name == "consultar_pedido":
            result = tool_consultar_pedido(state["phone"], args.get("order_number", ""), args.get("school", ""))
            if isinstance(result, dict):
                if result.get("order_number"):
                    state["order_number"] = result.get("order_number")
                school = result.get("school") or result.get("canonical_school")
                if result.get("status") == "ok" and school:
                    state["school"] = school
            return result
        if name == "fechas_entrega":
            result = tool_fechas_entrega(args.get("school", ""))
            if result.get("status") == "ok" and result.get("escuela"):
                state["school"] = result["escuela"]
            return result
        if name == "buscar_producto":
            return tool_buscar_producto(args.get("school", ""), args.get("query", ""))
        if name == "catalogo_escuela":
            result = tool_catalogo_escuela(args.get("school", ""))
            if result.get("status") == "ok" and result.get("escuela"):
                state["school"] = result["escuela"]
            return result
        if name == "pasar_a_amairani":
            state["escalation"] = {
                "tipo": args.get("tipo") or "otro",
                "pregunta": (args.get("pregunta") or "").strip(),
                "motivo": (args.get("motivo") or "").strip(),
            }
            return {"status": "ok", "message": "Listo: Amairani recibe el aviso. Despídete brevemente."}
        return {"status": "error", "message": f"Herramienta desconocida: {name}"}
    except Exception as exc:
        logger.exception("Error en la herramienta %s", name)
        return {"status": "error", "message": f"No se pudo consultar ({type(exc).__name__}). No inventes: "
                                                "si no puedes contestar sin este dato, pasa a Amairani."}


def process_message(data: ChatRequest, phone: str) -> dict:
    contact = str(data.contact_id or "anonimo")
    user_text = (data.message or "").strip()
    state: dict[str, Any] = {"phone": phone, "school": data.school, "order_number": data.order_number,
                             "escalation": None, "tools": []}
    if not user_text:
        return {"reply": "", "skip": True}

    knowledge, source = _knowledge()
    system = [
        {"type": "text", "text": SYSTEM_RULES + "\n\nBASE DE CONOCIMIENTO\n" + knowledge,
         "cache_control": {"type": "ephemeral"}},
        {"type": "text", "text": _context_block(data, bool(base._phone10(phone)))},
    ]
    messages = _history_get(contact) + [{"role": "user", "content": user_text}]

    reply = ""
    try:
        client = _client()
        for _ in range(CLAUDE_MAX_ROUNDS):
            response = client.messages.create(
                model=ANTHROPIC_MODEL, max_tokens=CLAUDE_MAX_TOKENS,
                system=system, tools=TOOLS, messages=messages,
            )
            content = [d for d in (_block_to_dict(b) for b in response.content) if d]
            messages.append({"role": "assistant", "content": content})
            if response.stop_reason == "tool_use":
                results = []
                for block in content:
                    if block["type"] != "tool_use":
                        continue
                    state["tools"].append(block["name"])
                    result = _run_tool(block["name"], block.get("input") or {}, state)
                    results.append({"type": "tool_result", "tool_use_id": block["id"],
                                    "content": json.dumps(result, ensure_ascii=False, default=str)[:15000]})
                messages.append({"role": "user", "content": results})
                continue
            reply = _whatsapp("\n".join(b["text"] for b in content if b["type"] == "text"))
            break
    except Exception:
        logger.exception("Error llamando a Claude para %s", contact)
        reply = ""

    if not reply:
        reply = "Déjame confirmarlo con el equipo y te respondemos en breve."
        if not state["escalation"]:
            state["escalation"] = {"tipo": "sin_respuesta", "pregunta": user_text[:300],
                                   "motivo": "La IA no pudo generar una respuesta."}

    _history_add(contact, user_text, reply)
    return {
        "reply": reply,
        "school": state.get("school"),
        "order_number": state.get("order_number"),
        "needs_human": bool(state["escalation"]),
        "escalation": state["escalation"],
        "tools_used": state["tools"],
        "knowledge_source": source,
        "model": ANTHROPIC_MODEL,
    }


# ----------------------------------------------------------------------
# ManyChat
# ----------------------------------------------------------------------

def _mc_info(contact_id: str) -> dict:
    if not base.MANYCHAT_API_KEY or not str(contact_id).isdigit():
        return {}
    try:
        response = requests.get(
            f"{base.MANYCHAT_API}/fb/subscriber/getInfo", params={"subscriber_id": contact_id},
            headers={"Authorization": f"Bearer {base.MANYCHAT_API_KEY}"}, timeout=8,
        )
        return (response.json() or {}).get("data") or {}
    except Exception:
        logger.warning("No se pudo leer el contacto %s en ManyChat", contact_id, exc_info=True)
        return {}


def _send_text(subscriber_id: int, text: str) -> None:
    base._manychat_post("/fb/sending/sendContent", {
        "subscriber_id": subscriber_id,
        "data": {"version": "v2", "content": {"type": "whatsapp",
                                              "messages": [{"type": "text", "text": text}]}},
    })


def _deliver(data: ChatRequest, info: dict, result: dict) -> None:
    subscriber_id = int(data.contact_id)
    _send_text(subscriber_id, result["reply"])

    for field, value in ((base.MC_FIELDS["school"], result.get("school")),
                         (base.MC_FIELDS["order_number"], result.get("order_number")),
                         (base.MC_FIELDS["needs_human"], bool(result.get("needs_human")))):
        if value in (None, ""):
            continue
        try:
            base._manychat_post("/fb/subscriber/setCustomFieldByName",
                                {"subscriber_id": subscriber_id, "field_name": field, "field_value": value})
        except Exception:
            logger.warning("No se pudo guardar %s en ManyChat", field, exc_info=True)

    escalation = result.get("escalation")
    if not escalation:
        return
    # Con estos casos la IA se calla hasta que Amairani quite la etiqueta. Con "sin_respuesta"
    # la IA sigue contestando lo demás mientras el equipo responde esa pregunta.
    if escalation.get("tipo") in PAUSE_TYPES:
        try:
            base._manychat_post("/fb/subscriber/addTagByName",
                                {"subscriber_id": subscriber_id, "tag_name": HUMAN_TAG})
        except Exception:
            logger.warning("No se pudo poner la etiqueta %s", HUMAN_TAG, exc_info=True)

    name = " ".join(x for x in (info.get("first_name"), info.get("last_name")) if x) or data.first_name or "Sin nombre"
    phone = info.get("whatsapp_phone") or info.get("phone") or ""
    tipos = {"sin_respuesta": "Pregunta", "prospecto": "Prospecto", "cambio": "Cambio", "queja": "Queja",
             "cancelacion": "Cancelación", "pago": "Pago", "pide_persona": "Pide una persona"}
    tipo = escalation.get("tipo") or "sin_respuesta"
    school = result.get("school") or "escuela sin confirmar"
    order = result.get("order_number") or "sin folio"
    if tipo == "sin_respuesta":
        code = "P" + _base36(int(time.time()) // 7)[-4:].upper().rjust(4, "0")
        _pending_add(code, str(data.contact_id), name, school, order, escalation.get("pregunta") or "")
        aviso = (f"❓ *Pregunta #{code}*\n{name} {phone}\nEscuela: {school} · Pedido: {order}\n"
                 f"Pregunta: {escalation.get('pregunta')}\n\n"
                 f"Contesta aquí empezando con *#{code}* y tu respuesta. La IA se la manda a la mamá y la aprende.")
    else:
        aviso = (f"🔔 *{tipos.get(tipo, tipo)}* · {name} {phone}\nEscuela: {school} · Pedido: {order}\n"
                 f"Pide: {escalation.get('pregunta')}\nMotivo: {escalation.get('motivo')}\n"
                 f"Atiéndela desde el Inbox de ManyChat y quítale la etiqueta \"{HUMAN_TAG}\" al terminar.")
    _notify_amairani(aviso)


def _base36(n: int) -> str:
    chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    out = ""
    while n:
        n, r = divmod(n, 36)
        out = chars[r] + out
    return out or "0"


_AMAIRANI_CACHE: dict[str, Any] = {"id": None, "ts": 0.0}


def _amairani_subscriber() -> Optional[int]:
    if AMAIRANI_SUBSCRIBER_ID.isdigit():
        return int(AMAIRANI_SUBSCRIBER_ID)
    if not AMAIRANI_PHONE:
        return None
    if _AMAIRANI_CACHE["id"] and time.time() - _AMAIRANI_CACHE["ts"] < 3600:
        return _AMAIRANI_CACHE["id"]
    for candidate in (f"+52{AMAIRANI_PHONE}", f"+521{AMAIRANI_PHONE}", f"52{AMAIRANI_PHONE}"):
        try:
            response = requests.get(
                f"{base.MANYCHAT_API}/fb/subscriber/findBySystemField", params={"phone": candidate},
                headers={"Authorization": f"Bearer {base.MANYCHAT_API_KEY}"}, timeout=8)
            data = (response.json() or {}).get("data")
            found = data[0] if isinstance(data, list) and data else data if isinstance(data, dict) else None
            if found and found.get("id"):
                _AMAIRANI_CACHE.update({"id": int(found["id"]), "ts": time.time()})
                return _AMAIRANI_CACHE["id"]
        except Exception:
            logger.warning("No se pudo buscar a Amairani en ManyChat", exc_info=True)
    return None


_UNSENT: list[str] = []


def _notify_amairani(text: str) -> bool:
    """Avisa a Amairani. Si todavía no se sabe su contacto o WhatsApp no deja escribirle
    (más de 24 h sin que ella escriba), el aviso se guarda y se manda en cuanto ella escriba."""
    subscriber = _amairani_subscriber()
    if subscriber:
        try:
            _send_text(subscriber, text)
            return True
        except Exception:
            logger.warning("No se pudo avisar a Amairani (¿más de 24 h desde su último mensaje?)", exc_info=True)
    else:
        logger.warning("Todavía no sé el contacto de Amairani en ManyChat; guardo el aviso")
    _UNSENT.append(text)
    del _UNSENT[:-30]
    return False


def _amairani_wrote(contact_id: str) -> None:
    """Amairani escribió: recordamos su contacto y le mandamos los avisos pendientes."""
    if str(contact_id).isdigit():
        if _AMAIRANI_CACHE.get("id") != int(contact_id):
            logger.info("Contacto de Amairani en ManyChat: %s", contact_id)
        _AMAIRANI_CACHE.update({"id": int(contact_id), "ts": time.time() + 10 ** 9})
    pending, _UNSENT[:] = list(_UNSENT), []
    for text in pending:
        _notify_amairani(text)


ANSWER_PROMPT = """Eres el asistente de Sporthouse en WhatsApp. Una mamá hizo una pregunta que no sabías y la persona del equipo (Amairani) ya respondió. Redacta el mensaje para la mamá usando SOLO lo que dijo el equipo: corto (máximo 3 líneas), cálido, en el idioma de la mamá, sin mencionar a Amairani ni que "el equipo te pidió decir". Además decide si la respuesta sirve para otras mamás (información general de la escuela, productos, entregas, políticas) o si es solo de este caso (su pedido, su pago, algo personal).
Responde SOLO con JSON: {"mensaje": "...", "general": true|false, "pregunta_general": "la pregunta escrita de forma general", "respuesta_general": "la respuesta escrita de forma general, sin datos de la mamá"}"""


def _handle_amairani_answer(code: str, answer: str) -> None:
    pending = _pending_take(code)
    if not pending:
        _notify_amairani(f"No encontré la pregunta #{code} pendiente (¿ya se contestó o el código está mal?).")
        return
    contact_id = pending["contact_id"]
    history = _history_get(contact_id)
    convo = "\n".join(f"{m['role']}: {m['content']}" for m in history[-6:] if isinstance(m.get("content"), str))
    user_msg = (f"Escuela: {pending['school']} · Pedido: {pending['order']}\n"
                f"Pregunta de la mamá ({pending['name']}): {pending['question']}\n"
                f"Conversación reciente:\n{convo or '(sin historial)'}\n\n"
                f"Respuesta del equipo: {answer}")
    parsed = {}
    try:
        response = _client().messages.create(
            model=ANTHROPIC_MODEL, max_tokens=600, system=ANSWER_PROMPT,
            messages=[{"role": "user", "content": user_msg}])
        raw = "".join(b.text for b in response.content if getattr(b, "type", "") == "text").strip()
        raw = raw[raw.find("{"): raw.rfind("}") + 1]
        parsed = json.loads(raw) if raw else {}
    except Exception:
        logger.exception("No se pudo redactar la respuesta de Amairani")
    message = _whatsapp(parsed.get("mensaje") or answer)
    try:
        _send_text(int(contact_id), message)
    except Exception:
        logger.exception("No se pudo mandar la respuesta a la mamá %s", contact_id)
        _notify_amairani(f"⚠️ No pude mandarle la respuesta de #{code} a {pending['name']} "
                         "(quizá pasaron más de 24 h). Contéstale desde el Inbox de ManyChat.")
        return
    _history_add(contact_id, "(respuesta del equipo a su pregunta)", message)
    learned = bool(parsed.get("general"))
    if learned:
        _learned_add(pending["school"], parsed.get("pregunta_general") or pending["question"],
                     parsed.get("respuesta_general") or answer)
    _notify_amairani(f"✅ Le respondí a {pending['name']}:\n«{message}»\n"
                     + ("📚 Lo guardé para responder igual a otras mamás." if learned
                        else "Solo para este caso (no lo guardé como respuesta general)."))


def _has_human_tag(info: dict) -> bool:
    return any((t or {}).get("name", "").strip().lower() == HUMAN_TAG.lower() for t in info.get("tags") or [])


def _run_async(data: ChatRequest) -> None:
    try:
        with base._contact_lock(data):
            info = _mc_info(str(data.contact_id))
            sender = base._phone10(info.get("whatsapp_phone") or info.get("phone"))
            match = CODE_RE.match(data.message or "")
            if AMAIRANI_PHONE and sender == AMAIRANI_PHONE:
                _amairani_wrote(str(data.contact_id))
            if AMAIRANI_PHONE and sender == AMAIRANI_PHONE and match:
                _handle_amairani_answer(match.group(1).upper(), (data.message or "")[match.end():].strip())
                return
            if _has_human_tag(info):
                logger.info("Contacto %s con etiqueta %s: la IA no contesta", data.contact_id, HUMAN_TAG)
                return
            # El teléfono sale de ManyChat, no del cuerpo de la petición, para que nadie
            # pueda pedir los pedidos de otro número.
            phone = info.get("whatsapp_phone") or info.get("phone") or ""
            result = process_message(data, phone)
            if result.get("skip"):
                return
            _deliver(data, info, result)
    except Exception:
        logger.exception("Error en /claude/chat_async para el contacto %s", data.contact_id)


def _claude_enabled_for(contact_id: str) -> tuple[bool, dict]:
    """En modo prueba solo contestan con Claude los teléfonos de CLAUDE_TEST_PHONES; los demás
    siguen con la IA anterior (CLAUDE_FALLBACK_URL)."""
    if CLAUDE_ROUTE_MODE != "prueba":
        return True, {}
    info = _mc_info(contact_id)
    phone = base._phone10(info.get("whatsapp_phone") or info.get("phone"))
    return bool(phone and (phone in CLAUDE_TEST_PHONES or phone == AMAIRANI_PHONE)), info


def _forward_to_fallback(body: dict) -> dict:
    try:
        response = requests.post(CLAUDE_FALLBACK_URL, json=body, timeout=10)
        return response.json()
    except Exception:
        logger.exception("No se pudo reenviar el mensaje a la IA anterior")
        return {"status": "error", "message": "No se pudo reenviar a la IA anterior."}


@router.post("/chat_async")
async def chat_async(request: Request):
    body = await request.json()
    data = ChatRequest(**body)
    if not data.contact_id or not str(data.contact_id).isdigit():
        return {"status": "error", "message": "Falta contact_id válido."}
    if CLAUDE_ROUTE_MODE == "prueba" or CLAUDE_ROUTE_MODE == "anterior":
        enabled, _ = (False, {}) if CLAUDE_ROUTE_MODE == "anterior" else await run_in_threadpool(
            _claude_enabled_for, str(data.contact_id))
        if not enabled:
            return await run_in_threadpool(_forward_to_fallback, body)
    if not ANTHROPIC_API_KEY or not base.MANYCHAT_API_KEY:
        return {"status": "error", "message": "Falta ANTHROPIC_API_KEY o MANYCHAT_API_KEY."}
    threading.Thread(target=_run_async, args=(data,), daemon=True).start()
    return {"status": "accepted"}


@router.post("/chat")
def chat_test(data: ChatRequest, x_test_key: str = Header(default="")):
    """Pruebas: contesta en la respuesta HTTP sin mandar nada por ManyChat."""
    if not CLAUDE_TEST_KEY or x_test_key != CLAUDE_TEST_KEY:
        return {"status": "error", "message": "Falta o no coincide x-test-key."}
    data.contact_id = data.contact_id or f"prueba-{base._phone10(data.phone) or 'sin-telefono'}"
    with base._contact_lock(data):
        return process_message(data, data.phone or "")


@router.post("/test/quitar_etiqueta")
def test_untag(contact_id: str, x_test_key: str = Header(default="")):
    """Pruebas: quita la etiqueta de atención humana a un contacto de la lista de prueba."""
    if not CLAUDE_TEST_KEY or x_test_key != CLAUDE_TEST_KEY:
        return {"status": "error", "message": "Falta o no coincide x-test-key."}
    info = _mc_info(contact_id)
    if base._phone10(info.get("whatsapp_phone") or info.get("phone")) not in CLAUDE_TEST_PHONES:
        return {"status": "error", "message": "Solo para contactos de prueba."}
    base._manychat_post("/fb/subscriber/removeTagByName", {"subscriber_id": int(contact_id), "tag_name": HUMAN_TAG})
    return {"status": "ok"}


@router.get("/health")
def health():
    text, source = _knowledge()
    return {"status": "ok", "model": ANTHROPIC_MODEL, "anthropic_key": bool(ANTHROPIC_API_KEY),
            "route_mode": CLAUDE_ROUTE_MODE, "test_phones": len(CLAUDE_TEST_PHONES),
            "knowledge_source": source, "knowledge_chars": len(text),
            "human_tag": HUMAN_TAG, "amairani_configured": bool(AMAIRANI_SUBSCRIBER_ID.isdigit() or AMAIRANI_PHONE)}
