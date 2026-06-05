from decimal import Decimal, InvalidOperation, ROUND_FLOOR, ROUND_HALF_UP, localcontext
import math
import re

from flask import Flask, render_template, request, redirect, url_for, session, flash
from werkzeug.security import generate_password_hash, check_password_hash

from database import init_db, get_db, get_user_progress
from content import MODULES, get_module
from chatbot import reply as chatbot_reply

app = Flask(__name__)
app.secret_key = "cambia-esta-clave-en-produccion"

TOTAL_MODULES = len(MODULES)


def current_user():
    uid = session.get("user_id")
    if not uid:
        return None
    conn = get_db()
    user = conn.execute("SELECT * FROM users WHERE id=?", (uid,)).fetchone()
    conn.close()
    return user


def login_required(fn):
    from functools import wraps
    @wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("user_id"):
            return redirect(url_for("login"))
        if current_user() is None:
            session.clear()
            flash("Tu sesión anterior ya no es válida. Inicia sesión de nuevo.")
            return redirect(url_for("login"))
        return fn(*args, **kwargs)
    return wrapper


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        if len(username) < 3 or len(password) < 4:
            flash("Usuario mínimo 3 caracteres, contraseña mínimo 4.")
            return render_template("register.html")
        conn = get_db()
        try:
            conn.execute(
                "INSERT INTO users (username, password_hash) VALUES (?, ?)",
                (username, generate_password_hash(password)),
            )
            conn.commit()
        except Exception:
            conn.close()
            flash("Ese usuario ya existe.")
            return render_template("register.html")
        conn.close()
        flash("Cuenta creada. Inicia sesión.")
        return redirect(url_for("login"))
    return render_template("register.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = (request.form.get("username") or "").strip()
        password = request.form.get("password") or ""
        conn = get_db()
        user = conn.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()
        conn.close()
        if user and check_password_hash(user["password_hash"], password):
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            return redirect(url_for("dashboard"))
        flash("Usuario o contraseña incorrectos.")
    return render_template("login.html")


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/")
@login_required
def dashboard():
    user = current_user()
    progress = get_user_progress(user["id"], TOTAL_MODULES)
    return render_template(
        "dashboard.html",
        user=user,
        modules=MODULES,
        progress=progress,
    )


@app.route("/module/<int:module_id>", methods=["GET", "POST"])
@login_required
def module_view(module_id):
    module = get_module(module_id)
    if not module:
        return redirect(url_for("dashboard"))
    user = current_user()
    if request.method == "POST":
        conn = get_db()
        conn.execute(
            "INSERT OR REPLACE INTO progress (user_id, module_id, completed) VALUES (?, ?, 1)",
            (user["id"], module_id),
        )
        conn.commit()
        conn.close()
        flash("Módulo marcado como completado.")
        return redirect(url_for("module_view", module_id=module_id))

    progress = get_user_progress(user["id"], TOTAL_MODULES)
    return render_template("module.html", module=module, progress=progress)


@app.route("/quiz/<int:module_id>", methods=["GET", "POST"])
@login_required
def quiz(module_id):
    module = get_module(module_id)
    if not module:
        return redirect(url_for("dashboard"))
    user = current_user()
    result = None
    if request.method == "POST":
        score = 0
        total = len(module["quiz"])
        details = []
        for i, q in enumerate(module["quiz"]):
            given = request.form.get(f"q{i}")
            try:
                given_i = int(given) if given is not None else -1
            except ValueError:
                given_i = -1
            correct = given_i == q["answer"]
            if correct:
                score += 1
            details.append({
                "q": q["q"],
                "options": q["options"],
                "given": given_i,
                "answer": q["answer"],
                "correct": correct,
            })
        conn = get_db()
        conn.execute(
            "INSERT INTO quiz_results (user_id, module_id, score, total) VALUES (?, ?, ?, ?)",
            (user["id"], module_id, score, total),
        )
        conn.commit()
        conn.close()
        result = {"score": score, "total": total, "details": details}

    return render_template("quiz.html", module=module, result=result)


MAX_FULL_RESULT_DIGITS = 5000
DISPLAY_DECIMALS = 2
APPROX_DECIMALS = 10


def _parse_number(raw: str) -> Decimal:
    """Convierte montos escritos por personas a Decimal, aceptando formatos latinos y anglosajones."""
    if raw is None:
        raise ValueError("vacio")

    s = str(raw).strip().replace("\u00a0", "")
    s = re.sub(r"(?i)\b(cop|usd|eur|pesos?)\b", "", s)
    s = s.replace(" ", "").replace("_", "").replace("%", "").replace("$", "")
    if not s:
        raise ValueError("vacio")
    if not re.fullmatch(r"[-+]?\d[\d.,]*", s):
        raise ValueError("caracteres_invalidos")

    sign = ""
    if s[0] in "+-":
        sign, s = s[0], s[1:]
    if not s or not re.search(r"\d", s):
        raise ValueError("numero_invalido")

    dot_count = s.count(".")
    comma_count = s.count(",")

    if dot_count and comma_count:
        last_dot = s.rfind(".")
        last_comma = s.rfind(",")
        decimal_sep = "," if last_comma > last_dot else "."
        thousands_sep = "." if decimal_sep == "," else ","
        s = s.replace(thousands_sep, "").replace(decimal_sep, ".")
    elif dot_count or comma_count:
        sep = "." if dot_count else ","
        parts = s.split(sep)
        if any(part == "" for part in parts):
            raise ValueError("formato_invalido")
        if len(parts) > 2:
            if all(len(part) == 3 for part in parts[1:]):
                s = "".join(parts)
            else:
                s = "".join(parts[:-1]) + "." + parts[-1]
        else:
            left, right = parts
            if len(right) == 3 and 1 <= len(left) <= 3:
                s = left + right
            else:
                s = left + "." + right

    try:
        value = Decimal(sign + s)
    except InvalidOperation as exc:
        raise ValueError("numero_invalido") from exc
    if not value.is_finite():
        raise ValueError("numero_invalido")
    return value


def _group_integer_text(integer_text: str) -> str:
    if len(integer_text) <= 3:
        return integer_text
    groups = []
    while integer_text:
        groups.append(integer_text[-3:])
        integer_text = integer_text[:-3]
    return ".".join(reversed(groups))


def _format_plain_decimal(value: Decimal, places: int = DISPLAY_DECIMALS) -> str:
    """Formatea un Decimal completo sin usar notación científica."""
    value = Decimal(value)
    sign = "-" if value < 0 else ""
    value = abs(value)
    quant = Decimal(1).scaleb(-places)
    with localcontext() as ctx:
        ctx.prec = max(50, len(value.as_tuple().digits) + places + 10, value.adjusted() + places + 10)
        rounded = value.quantize(quant, rounding=ROUND_HALF_UP)
    whole, _, frac = format(rounded, "f").partition(".")
    whole = _group_integer_text(whole)
    if places <= 0:
        return sign + whole
    return sign + whole + "," + frac.ljust(places, "0")[:places]


def _format_integer_decimal(value: Decimal) -> str:
    value = Decimal(value)
    if value.adjusted() > 1000:
        return _format_scientific_from_log10(_decimal_log10_approx(value), places=4, include_digits=False)
    with localcontext() as ctx:
        ctx.prec = max(50, value.adjusted() + 10)
        integer_value = value.to_integral_value(rounding=ROUND_FLOOR)
    return _format_plain_decimal(integer_value, 0)


def _decimal_log10_approx(value: Decimal) -> Decimal:
    """Aproxima log10(value) usando solo los primeros dígitos; evita desbordes."""
    value = abs(Decimal(value))
    if value <= 0:
        raise ValueError("log10_no_positivo")
    tup = value.as_tuple()
    digits = tup.digits or (0,)
    adjusted = Decimal(len(digits) + tup.exponent - 1)
    leading_len = min(18, len(digits))
    leading = int("".join(str(d) for d in digits[:leading_len]))
    mantissa = leading / (10 ** (leading_len - 1))
    return adjusted + Decimal(str(math.log10(mantissa)))


def _format_scientific_from_log10(log10_value: Decimal, places: int = APPROX_DECIMALS, include_digits: bool = True) -> str:
    """Muestra números enormes como aproximación sin notación tipo 1e+20."""
    with localcontext() as ctx:
        ctx.prec = 80
        floor_log = Decimal(log10_value).to_integral_value(rounding=ROUND_FLOOR)
        fraction = Decimal(log10_value) - floor_log
    mantissa = Decimal(str(10 ** float(fraction)))
    if mantissa >= 10:
        mantissa = mantissa / Decimal(10)
        floor_log += 1
    approx = f"≈ {_format_plain_decimal(mantissa, places)} × 10^{_format_integer_decimal(floor_log)}"
    if not include_digits:
        return approx
    digits = floor_log + 1
    return f"{approx} ({_format_integer_decimal(digits)} dígitos aprox.)"


def _format_smart_decimal(value: Decimal, places: int = DISPLAY_DECIMALS) -> str:
    """Formatea completo cuando es viable; si es gigantesco, devuelve una aproximación legible."""
    value = Decimal(value)
    if value == 0:
        return _format_plain_decimal(value, places)
    sign = "-" if value < 0 else ""
    abs_value = abs(value)
    if abs_value.adjusted() + 1 > MAX_FULL_RESULT_DIGITS:
        return sign + _format_scientific_from_log10(_decimal_log10_approx(abs_value))
    return _format_plain_decimal(value, places)


def _calculate_compound_interest(principal: Decimal, rate: Decimal, years: Decimal) -> dict:
    base = Decimal("1") + (rate / Decimal("100"))

    if rate == 0:
        final = principal
        gain = Decimal("0")
        return {
            "final": _format_smart_decimal(final),
            "gain": _format_smart_decimal(gain),
            "principal": _format_smart_decimal(principal),
            "rate": _format_smart_decimal(rate),
            "years": _format_smart_decimal(years, 0) if years == years.to_integral_value() else _format_smart_decimal(years),
        }

    with localcontext() as ctx:
        ctx.prec = 80
        log10_final = _decimal_log10_approx(principal) + (years * _decimal_log10_approx(base))

    if log10_final >= Decimal(MAX_FULL_RESULT_DIGITS):
        approx_final = _format_scientific_from_log10(log10_final)
        return {
            "final": approx_final,
            "gain": approx_final,
            "principal": _format_smart_decimal(principal),
            "rate": _format_smart_decimal(rate),
            "years": _format_smart_decimal(years, 0) if years == years.to_integral_value() else _format_smart_decimal(years),
        }

    try:
        target_digits = max(1, int(log10_final.to_integral_value(rounding=ROUND_FLOOR)) + 1)
        with localcontext() as ctx:
            ctx.prec = max(80, target_digits + 30)
            ctx.Emax = max(999999, target_digits + 100)
            ctx.Emin = -999999
            final = principal * ((base.ln() * years).exp())
        gain = final - principal
        return {
            "final": _format_smart_decimal(final),
            "gain": _format_smart_decimal(gain),
            "principal": _format_smart_decimal(principal),
            "rate": _format_smart_decimal(rate),
            "years": _format_smart_decimal(years, 0) if years == years.to_integral_value() else _format_smart_decimal(years),
        }
    except Exception:
        approx_final = _format_scientific_from_log10(log10_final)
        return {
            "final": approx_final,
            "gain": approx_final,
            "principal": _format_smart_decimal(principal),
            "rate": _format_smart_decimal(rate),
            "years": _format_smart_decimal(years, 0) if years == years.to_integral_value() else _format_smart_decimal(years),
        }

@app.route("/calculator", methods=["GET", "POST"])
@login_required
def calculator():
    result = None
    error = None
    form = {"principal": "", "rate": "", "years": ""}
    if request.method == "POST":
        form["principal"] = request.form.get("principal", "")
        form["rate"] = request.form.get("rate", "")
        form["years"] = request.form.get("years", "")
        try:
            principal = _parse_number(form["principal"])
            rate = _parse_number(form["rate"])
            years = _parse_number(form["years"])
            if principal <= 0:
                error = "El monto inicial debe ser mayor a 0."
            elif years <= 0:
                error = "Los años deben ser mayores a 0."
            elif rate < 0:
                error = "La tasa de interés no puede ser negativa."
            else:
                result = _calculate_compound_interest(principal, rate, years)
        except (ValueError, InvalidOperation, OverflowError, ZeroDivisionError):
            error = ("Ingresa números válidos. Puedes usar puntos o comas como separadores "
                     "(ej: 1.000.000 o 1,000,000). El monto y los años deben ser mayores a 0.")
    return render_template("calculator.html", result=result, error=error, form=form)


@app.route("/chat", methods=["GET", "POST"])
@login_required
def chat():
    history = session.get("chat_history", [])
    if request.method == "POST":
        msg = (request.form.get("message") or "").strip()
        if msg:
            answer = chatbot_reply(msg, history)
            history.append({"role": "user", "content": msg})
            history.append({"role": "assistant", "content": answer})
            session["chat_history"] = history[-20:]
        return redirect(url_for("chat"))
    return render_template("chat.html", history=history)


@app.route("/chat/clear")
@login_required
def chat_clear():
    session["chat_history"] = []
    return redirect(url_for("chat"))

@app.route("/instrucciones")
def instrucciones():
    return render_template("instrucciones.html")


init_db()  # ensure tables exist on startup

if __name__ == "__main__":
    init_db()
    import os
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT",5000)))
