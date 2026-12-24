import json
import os
import re
from datetime import datetime
from pathlib import Path

from telegram import Update
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

DATA_FILE = Path(os.environ.get("DATA_PATH", "ops_state.json"))

PRICING = {
    "Baba 60%": {1: 10, 2: 20, 3: 25, 4: 32, 5: 40, 10: 75},
    "Boost 80%": {1: 15, 2: 30, 3: 40, 4: 52, 5: 65, 10: 120},
    "Premium":  {1: 20, 2: 35, 3: 50, 4: 65, 5: 80, 10: 150},
    "Schocko":  {1: 10, 2: 20, 4: 30, 5: 40},
    "Cali":     {1: 10, 2: 20, 4: 30, 5: 40},
}

DEFAULT_STATE = {
    "stock": {
        "Baba 60%": 30,
        "Boost 80%": 25,
        "Premium": 20,
        "Schocko": 15,
        "Cali": 15,
        "Giveaway-Reserve": 2,
    },
    "orders": [],
    "giveaway_lose": {},
    "slots": [],
}


def load_state() -> dict:
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    if not DATA_FILE.exists():
        save_state(DEFAULT_STATE)
        return json.loads(json.dumps(DEFAULT_STATE))
    with open(DATA_FILE, "r", encoding="utf-8") as f:
        return json.load(f)


def save_state(state: dict) -> None:
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)


def calc_price(sorte: str, qty: int) -> int | None:
    tiers = PRICING.get(sorte)
    if not tiers:
        return None
    if qty in tiers:
        return tiers[qty]
    best = qty * tiers[1]
    for k, v in sorted(tiers.items(), reverse=True):
        if k <= qty:
            rem = qty - k
            cand = v + (calc_price(sorte, rem) or rem * tiers[1])
            if cand < best:
                best = cand
    return best


def normalize_sorte(raw: str) -> str | None:
    key = raw.strip().lower()
    mapping = {
        "baba": "Baba 60%",
        "baba 60%": "Baba 60%",
        "gelb": "Baba 60%",
        "60": "Baba 60%",
        "boost": "Boost 80%",
        "boost 80%": "Boost 80%",
        "rot": "Boost 80%",
        "80": "Boost 80%",
        "premium": "Premium",
        "blau": "Premium",
        "schocko": "Schocko",
        "choco": "Schocko",
        "cali": "Cali",
        "kali": "Cali",
    }
    return mapping.get(key)


async def start_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    text = (
        "Pure Blue / Baba Ops-Bot (100% Transparenz)\n\n"
        "Befehle:\n"
        "/order @kunde Sorte Menge [Abholung|Versand] [Acc1|Acc2]\n"
        "/ship <OrderID> <Tracking>\n"
        "/stock – Bestand anzeigen\n"
        "/setstock <Sorte> <Zahl> – Bestand setzen\n"
        "/slot <14:00-15:00> <Abholung|Versand> <Notiz>\n"
        "/los @empfehler <Anzahl> – Giveaway-Lose (01.01.2027)\n"
        "/summary – Tagesübersicht"
    )
    await update.message.reply_text(text)


async def stock_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = load_state()
    lines = ["Aktueller Bestand (beide sichtbar):"]
    for k, v in state["stock"].items():
        warn = " ⚠️ NIEDRIG" if k != "Giveaway-Reserve" and v <= 5 else ""
        lines.append(f"• {k}: {v}{warn}")
    await update.message.reply_text("\n".join(lines))


async def setstock_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if len(context.args) < 2:
        await update.message.reply_text("Nutze: /setstock <Sorte> <Zahl>")
        return
    sorte = normalize_sorte(" ".join(context.args[:-1]))
    if not sorte:
        await update.message.reply_text("Unbekannte Sorte. Nutze: Baba, Boost, Premium, Schocko, Cali.")
        return
    try:
        qty = int(context.args[-1])
    except ValueError:
        await update.message.reply_text("Zahl ungültig.")
        return
    state = load_state()
    state["stock"][sorte] = qty
    save_state(state)
    await update.message.reply_text(f"Bestand aktualisiert: {sorte} = {qty}")


async def order_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if len(context.args) < 3:
        await update.message.reply_text("Nutze: /order @kunde Sorte Menge [Abholung|Versand] [Acc1|Acc2]")
        return
    kunde = context.args[0]
    sorte = normalize_sorte(context.args[1])
    if not sorte:
        await update.message.reply_text("Unbekannte Sorte. Nutze: Baba, Boost, Premium, Schocko, Cali.")
        return
    try:
        qty = int(context.args[2])
    except ValueError:
        await update.message.reply_text("Menge muss eine Zahl sein.")
        return
    art = context.args[3].capitalize() if len(context.args) >= 4 else "Abholung"
    acc = context.args[4] if len(context.args) >= 5 else "Beide"

    price = calc_price(sorte, qty)
    state = load_state()
    order_id = f"ORD-{len(state['orders']) + 1:03d}"
    state["stock"][sorte] = max(0, state["stock"].get(sorte, 0) - qty)

    state["orders"].append({
        "id": order_id,
        "time": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "account": acc,
        "customer": kunde,
        "sorte": sorte,
        "qty": qty,
        "art": art,
        "price": price,
        "status": "offen",
        "tracking": "",
    })
    save_state(state)

    warn = f"\n⚠️ Bestandswarnung: {sorte} nur noch {state['stock'][sorte]}!" if state["stock"][sorte] <= 5 else ""
    await update.message.reply_text(
        f"🆕 Neue Bestellung ({order_id})\n"
        f"• Account: {acc}\n"
        f"• Kunde: {kunde}\n"
        f"• Produkt: {qty}x {sorte} ({price} €)\n"
        f"• Art: {art}\n"
        f"• Restbestand {sorte}: {state['stock'][sorte]}{warn}"
    )


async def ship_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if len(context.args) < 2:
        await update.message.reply_text("Nutze: /ship <OrderID> <Tracking>")
        return
    order_id = context.args[0].upper()
    tracking = " ".join(context.args[1:])
    state = load_state()
    for o in state["orders"]:
        if o["id"] == order_id:
            o["status"] = "raus"
            o["tracking"] = tracking
            save_state(state)
            await update.message.reply_text(f"📦 Versand bestätigt ({order_id})\n• Kunde: {o['customer']}\n• Tracking: {tracking}")
            return
    await update.message.reply_text(f"Bestellung {order_id} nicht gefunden.")


async def slot_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if len(context.args) < 2:
        await update.message.reply_text("Nutze: /slot <14:00-15:00> <Abholung|Versand> <Notiz>")
        return
    window, typ = context.args[0], context.args[1]
    note = " ".join(context.args[2:]) if len(context.args) > 2 else "-"
    state = load_state()
    state["slots"].append({"time": datetime.now().strftime("%Y-%m-%d"), "window": window, "type": typ, "note": note})
    save_state(state)
    await update.message.reply_text(f"🗓️ Neuer Slot eingetragen: {window} | {typ} | {note}")


async def los_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if len(context.args) < 2:
        await update.message.reply_text("Nutze: /los @empfehler <Anzahl>")
        return
    user = context.args[0]
    try:
        cnt = int(context.args[1])
    except ValueError:
        await update.message.reply_text("Anzahl ungültig.")
        return
    state = load_state()
    state["giveaway_lose"][user] = state["giveaway_lose"].get(user, 0) + cnt
    save_state(state)
    await update.message.reply_text(
        f"🎁 Giveaway-Lose (Ziehung 01.01.2027)\n"
        f"• {user}: +{cnt} (Gesamt: {state['giveaway_lose'][user]})\n"
        f"• Alle Lose: {sum(state['giveaway_lose'].values())}"
    )


async def summary_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    state = load_state()
    orders = state["orders"]
    open_cnt = sum(1 for o in orders if o["status"] == "offen")
    shipped_cnt = sum(1 for o in orders if o["status"] == "raus")
    rev = sum(o["price"] or 0 for o in orders)
    await update.message.reply_text(
        "📊 Tagesübersicht (100% Transparenz)\n"
        f"• Bestellungen gesamt: {len(orders)} (offen: {open_cnt}, raus: {shipped_cnt})\n"
        f"• Umsatz (erfasst): {rev} €\n"
        f"• Giveaway-Lose: {sum(state['giveaway_lose'].values())} (Ziehung 01.01.2027)\n"
        f"• Slots heute: {len(state['slots'])}"
    )


async def forward_hint(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    raw = update.message.text or ""
    if re.search(r"(baba|boost|premium|schocko|cali)", raw, re.I):
        await update.message.reply_text("💡 Bestell-Text erkannt. Nutze z. B.:\n/order @kunde Schocko 4 Abholung Acc1")


def main() -> None:
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("Bitte TELEGRAM_BOT_TOKEN als Umgebungsvariable setzen.")

    app = ApplicationBuilder().token(token).build()
    for cmd, fn in [
        ("start", start_cmd),
        ("stock", stock_cmd),
        ("setstock", setstock_cmd),
        ("order", order_cmd),
        ("ship", ship_cmd),
        ("slot", slot_cmd),
        ("los", los_cmd),
        ("summary", summary_cmd),
    ]:
        app.add_handler(CommandHandler(cmd, fn))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, forward_hint))

    print("Ops-Bot läuft...")
    app.run_polling()


if __name__ == "__main__":
    main()