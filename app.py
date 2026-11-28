"""Local savings calculator, using only the Python standard library."""

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_CEILING, ROUND_HALF_UP, localcontext
import errno
from functools import partial
from html import escape
from http.cookies import SimpleCookie, CookieError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import socket
from string import Template
import sys
from typing import Optional
from urllib.parse import parse_qs, urlsplit


ROOT = Path(__file__).resolve().parent
PAGE = Template((ROOT / "index.html").read_text(encoding="utf-8"))
FRAGMENT = Template(PAGE.template.partition("<body>")[2].partition("</body>")[0])
STYLES = (ROOT / "style.css").read_bytes()
SCRIPTS = (ROOT / "app.js").read_bytes()
TRANSLATIONS = json.loads((ROOT / "translations.json").read_text(encoding="utf-8"))
LANGUAGES = {"en": "English", "da": "Dansk", "vi": "Tiếng Việt", "de": "Deutsch", "fr": "Français"}
CLIENT_MESSAGES = (
    "amount_help", "whole_vnd", "update_currency", "axis_unit", "no_maturity", "early",
    "at_maturity", "after_maturity", "payout_end_help", "payout_monthly_help", "payout_beginning_help",
)


def translate(language, key, **values):
    message = TRANSLATIONS[language][key]
    return message.format(**values) if values else message


english = partial(translate, "en")

DEFAULTS = {
    "initial": "100.000.000", "monthly": "", "fixed_rate": "3.5", "non_term_rate": "0.5",
    "deposit_date": "", "withdrawal_date": "", "method": "compound",
    "currency": "VND", "payout": "end",
    "term_length": "", "term_unit": "months", "language": "en",
    "view": "savings", "goal_amount": "", "goal_initial": "0", "goal_rate": "3.5",
    "goal_start": "", "goal_date": "", "goal_length": "", "goal_unit": "months",
    "monthly_enabled": "0", "withdrawal_enabled": "0",
}
AMOUNT_FIELDS = ("initial", "monthly")
GOAL_AMOUNT_FIELDS = ("goal_amount", "goal_initial")
VIEWS = ("savings", "goal")
DATE_FIELDS = ("deposit_date", "withdrawal_date")
TERM_UNITS = {"months": 1, "years": 12}
MAX_TERM_YEARS = 100
MAX_TERM_MONTHS = 12 * MAX_TERM_YEARS
ISO_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
WHOLE_NUMBER = re.compile(r"[0-9]+")
RATE_NUMBER = re.compile(r"[0-9]+(?:[,.][0-9]{1,2})?")
GROUPED_AMOUNT = re.compile(r"[0-9]{1,3}([,. ])[0-9]{3}(?:\1[0-9]{3})*")
METHODS = ("simple", "compound")
PAYOUTS = ("monthly", "end", "beginning")
AMOUNT_LIMITS = {"initial": Decimal("1000000000000"), "monthly": Decimal("10000000000")}
RATE_FIELDS = ("fixed_rate", "non_term_rate")


@dataclass(frozen=True)
class Currency:
    code: str
    locale: str
    grouping: str
    decimal: str
    places: int

    def amount(self, value: Decimal) -> str:
        return f"{value:,.{self.places}f}".translate(str.maketrans({",": self.grouping, ".": self.decimal}))

    def money(self, value: Decimal) -> str:
        return f"{self.amount(value)} {self.code}"

    @property
    def example(self) -> str:
        return self.amount(Decimal("1234.56") if self.places else Decimal("1000000"))


CURRENCIES = {currency.code: currency for currency in (
    Currency("VND", "vi-VN", ".", ",", 0),
    Currency("DKK", "da-DK", ".", ",", 2),
    Currency("EUR", "de-DE", ".", ",", 2),
    Currency("USD", "en-US", ",", ".", 2),
)}
DEFAULT_CURRENCY = CURRENCIES[DEFAULTS["currency"]]


def add_months(start: date, months: int) -> date:
    year, offset = divmod(start.year * 12 + start.month - 1 + months, 12)
    month = offset + 1
    return date(year, month, min(start.day, monthrange(year, month)[1]))


def default_fields() -> dict[str, str]:
    today = datetime.now(timezone(timedelta(hours=7))).date()
    return dict(DEFAULTS, deposit_date=today.isoformat(), goal_start=today.isoformat())


@dataclass(frozen=True)
class Term:
    start: date
    end: date
    months: int
    days: int

    @classmethod
    def between(cls, start: date, end: date) -> "Term":
        months = (end.year - start.year) * 12 + end.month - start.month
        if add_months(start, months) > end:
            months -= 1
        days = (end - add_months(start, months)).days
        return cls(start, end, months, days)

    def describe(self, t=english) -> str:
        years, months = divmod(self.months, 12)
        parts = [
            f"{amount} {t(unit if amount == 1 else unit + 's')}"
            for amount, unit in ((years, "year"), (months, "month"), (self.days, "day")) if amount
        ]
        if len(parts) < 2:
            return parts[0] if parts else f"0 {t('days')}"
        return f"{', '.join(parts[:-1])} {t('and')} {parts[-1]}"


@dataclass(frozen=True)
class RatePlan:
    annual_rate: Decimal
    description: str
    change_date: Optional[date] = None
    next_rate: Decimal = Decimal(0)

    def period_rate(self, start: date, end: date, month_days: int) -> Decimal:
        days = (end - start).days
        if self.change_date is None:
            return self.annual_rate * days / (1200 * month_days)
        first_days = max(0, (min(end, self.change_date) - start).days)
        weighted_rate = self.annual_rate * first_days + self.next_rate * (days - first_days)
        return weighted_rate / (1200 * month_days)


@dataclass(frozen=True)
class Checkpoint:
    day: date
    deposited: Decimal
    balance: Decimal
    interest_paid: Decimal = Decimal(0)
    payment: Decimal = Decimal(0)

    @property
    def interest(self) -> Decimal:
        with localcontext() as context:
            context.prec = 80
            return self.balance - self.deposited


@dataclass(frozen=True)
class Period:
    start: date
    end: date
    month_days: int
    full_month: bool


def interest_periods(term: Term) -> list[Period]:
    periods = []
    previous = term.start
    for month in range(1, term.months + bool(term.days) + 1):
        full_month = month <= term.months
        if full_month:
            day = add_months(term.start, month)
            month_days = (day - previous).days
        else:
            day = term.end
            next_month = previous.month % 12 + 1
            next_year = previous.year + (next_month == 1)
            next_day = min(term.start.day, monthrange(next_year, next_month)[1])
            month_days = monthrange(previous.year, previous.month)[1] - previous.day + next_day
        periods.append(Period(previous, day, month_days, full_month))
        previous = day
    return periods


def calculate(initial: Decimal, monthly: Decimal, term: Term, plan: RatePlan, method: str,
              currency: Currency = DEFAULT_CURRENCY, payout: str = "end") -> list[Checkpoint]:
    """Track funds and interest transfers at each relevant date."""
    if method not in METHODS:
        raise ValueError("Unknown interest method")
    if payout not in PAYOUTS:
        raise ValueError("Unknown interest payout")
    with localcontext() as context:
        context.prec = 80
        quantum = Decimal(1).scaleb(-currency.places)
        periods = interest_periods(term)
        rates = [plan.period_rate(period.start, period.end, period.month_days) for period in periods]
        remaining = [Decimal(0)] * (len(periods) + 1)
        if payout == "beginning":
            for index in range(len(periods) - 1, -1, -1):
                remaining[index] = rates[index] + remaining[index + 1]
        compounds = method == "compound" and payout == "end"

        def rounded(amount: Decimal) -> Decimal:
            return amount.quantize(quantum, rounding=ROUND_HALF_UP)

        balance = initial
        deposited = initial
        paid = rounded(initial * remaining[0])
        checkpoints = [Checkpoint(term.start, initial, initial + paid, paid, paid)]
        interval = 1 if term.months <= 24 else 12
        for index, (period, rate) in enumerate(zip(periods, rates), start=1):
            interest_base = balance if compounds else deposited
            if plan.change_date is not None and period.start < plan.change_date < period.end:
                partial_rate = plan.period_rate(period.start, plan.change_date, period.month_days)
                accrued = interest_base * partial_rate if payout != "beginning" else Decimal(0)
                checkpoints.append(Checkpoint(plan.change_date, deposited, rounded(balance + paid + accrued), paid))

            payment = Decimal(0)
            interest = interest_base * rate
            if payout == "end":
                balance += interest
            elif payout == "monthly":
                payment = rounded(interest)
            elif period.full_month:
                payment = rounded(monthly * remaining[index])
            if period.full_month:
                balance += monthly
                deposited += monthly
            if payout == "end" and period.end == term.end:
                payment = rounded(balance) - deposited
            paid += payment
            if payment or period.end in (term.end, plan.change_date) or index % interval == 0:
                total = balance if payout == "end" else balance + paid
                checkpoints.append(Checkpoint(period.end, deposited, rounded(total), paid, payment))
        return checkpoints


def parse_amount(raw: str, currency: Currency) -> Optional[Decimal]:
    whole = raw.replace("\u00a0", " ").replace("\u202f", " ")
    fraction = ""
    if currency.places:
        whole, marker, fraction = whole.partition(currency.decimal)
        if marker and (not WHOLE_NUMBER.fullmatch(fraction) or len(fraction) > currency.places):
            return None
        if marker and not whole:
            whole = "0"
    grouped = GROUPED_AMOUNT.fullmatch(whole)
    if grouped and (not currency.places or grouped[1] in (currency.grouping, " ")):
        whole = whole.replace(grouped[1], "")
    if not WHOLE_NUMBER.fullmatch(whole):
        return None
    return Decimal(f"{whole}.{fraction}" if fraction else whole)


def read_numbers(fields: dict[str, str], currency: Currency = DEFAULT_CURRENCY, t=english) -> tuple[dict[str, Decimal], dict[str, str]]:
    numbers = {}
    errors = {}
    for name, maximum in AMOUNT_LIMITS.items():
        raw = fields[name].strip()
        if name == "monthly" and not raw:
            raw = "0"
        number = parse_amount(raw, currency)
        if number is None or number > maximum:
            errors[name] = t("invalid_amount" if currency.places else "invalid_whole", max=currency.money(maximum))
        else:
            numbers[name] = number
    for name in RATE_FIELDS:
        raw = fields[name].strip()
        if not raw:
            continue
        number = Decimal(raw.replace(",", ".")) if RATE_NUMBER.fullmatch(raw) else None
        if number is None or number > 100:
            errors[name] = t("fixed_invalid" if name == "fixed_rate" else "nonterm_invalid")
        else:
            numbers[name] = number
    return numbers, errors


def maturity_after_term(fields: dict[str, str], deposit: Optional[date], errors: dict[str, str], t=english) -> Optional[date]:
    unit = fields["term_unit"]
    if unit not in TERM_UNITS:
        errors["term_unit"] = t("unit_error")
        return None
    months_per_unit = TERM_UNITS[unit]
    maximum = MAX_TERM_MONTHS // months_per_unit
    raw = fields["term_length"].strip()
    length = int(raw) if WHOLE_NUMBER.fullmatch(raw) else 0
    if not 1 <= length <= maximum:
        errors["term_length"] = t("term_max", max=maximum, unit=t(unit))
        return None
    if deposit is None:
        return None
    try:
        return add_months(deposit, length * months_per_unit)
    except ValueError:
        errors["term_length"] = t("date_overflow", date=readable_date(date.max, t))
        return None


def read_dates(fields: dict[str, str], errors: dict[str, str], t=english) -> dict[str, date]:
    dates = {}
    for name in DATE_FIELDS:
        raw = fields[name]
        if name == "withdrawal_date" and not raw:
            continue
        try:
            if not ISO_DATE.fullmatch(raw):
                raise ValueError
            dates[name] = date.fromisoformat(raw)
        except ValueError:
            errors[name] = t("deposit_invalid" if name == "deposit_date" else "withdrawal_invalid")
    if fields["term_length"].strip():
        maturity = maturity_after_term(fields, dates.get("deposit_date"), errors, t)
        if maturity is not None:
            dates["maturity_date"] = maturity
            if not fields["withdrawal_date"]:
                dates["withdrawal_date"] = maturity
    return dates


def read_term(dates: dict[str, date], errors: dict[str, str], t=english) -> Optional[Term]:
    start = dates.get("deposit_date")
    end = dates.get("withdrawal_date")
    if start is None or end is None:
        return None
    if end < start:
        errors["withdrawal_date"] = t("withdrawal_early")
        return None
    term = Term.between(start, end)
    if (term.months, term.days) > (MAX_TERM_MONTHS, 0):
        errors["withdrawal_date"] = t("withdrawal_max", years=MAX_TERM_YEARS)
        return None
    return term


def read_rate_plan(numbers: dict[str, Decimal], dates: dict[str, date], term: Term,
                   errors: dict[str, str], t=english, language: str = "en") -> Optional[RatePlan]:
    maturity = dates.get("maturity_date")
    fixed_applies = maturity is not None and term.end >= maturity
    non_term_applies = not fixed_applies or term.end != maturity
    if not fixed_applies:
        errors.pop("fixed_rate", None)
    if not non_term_applies:
        errors.pop("non_term_rate", None)
    if fixed_applies and "fixed_rate" not in numbers:
        errors.setdefault("fixed_rate", t("fixed_required"))
    if non_term_applies and "non_term_rate" not in numbers:
        errors.setdefault("non_term_rate", t("nonterm_required"))
    if errors:
        return None

    def rate_text(rate):
        value = f"{rate.normalize():f}"
        return value if language == "en" else value.replace(".", ",")

    if maturity is None or term.end < maturity:
        rate = numbers["non_term_rate"]
        key = "early_result" if maturity is not None else "nonterm_result"
        return RatePlan(rate, t(key, rate=rate_text(rate)))

    rate = numbers["fixed_rate"]
    if not non_term_applies:
        return RatePlan(rate, t("fixed_result", rate=rate_text(rate)))
    next_rate = numbers["non_term_rate"]
    description = t("split_result", rate=rate_text(rate), date=readable_date(maturity, t), next=rate_text(next_rate))
    return RatePlan(rate, description, maturity, next_rate)


def required_monthly_deposit(target: Decimal, initial: Decimal, term: Term,
                             plan: RatePlan, currency: Currency) -> Optional[Decimal]:
    with localcontext() as context:
        context.prec = 80
        growth = Decimal(1)
        contribution_factor = Decimal(0)
        for period in interest_periods(term):
            factor = 1 + plan.period_rate(period.start, period.end, period.month_days)
            growth *= factor
            contribution_factor = contribution_factor * factor + int(period.full_month)
        needed = target - initial * growth
        if needed <= 0:
            return Decimal(0)
        if not contribution_factor:
            return None
        quantum = Decimal(1).scaleb(-currency.places)
        return (needed / contribution_factor).quantize(quantum, rounding=ROUND_CEILING)


def render_goal(fields, currency, numbers, errors, submitted, t) -> str:
    empty = f'<section class="card empty"><h2>{t("goal_details")}</h2><p>{t("goal_empty")}</p></section>'
    if not submitted and not fields["goal_amount"].strip():
        return empty
    maximum = AMOUNT_LIMITS["initial"]
    for name in GOAL_AMOUNT_FIELDS:
        raw = fields[name].strip()
        amount = parse_amount(raw or ("0" if name == "goal_initial" else ""), currency)
        if amount is None or amount > maximum or (name == "goal_amount" and not amount):
            key = "goal_amount_error" if name == "goal_amount" else "invalid_amount" if currency.places else "invalid_whole"
            errors[name] = t(key, max=currency.money(maximum))
        else:
            numbers[name] = amount
    raw_rate = fields["goal_rate"].strip()
    rate = Decimal(raw_rate.replace(",", ".")) if RATE_NUMBER.fullmatch(raw_rate) else None
    if rate is None or rate > 100:
        errors["goal_rate"] = t("goal_rate_error")

    dates = {}
    for name in ("goal_start", "goal_date"):
        raw = fields[name]
        if name == "goal_date" and not raw:
            continue
        try:
            if not ISO_DATE.fullmatch(raw):
                raise ValueError
            dates[name] = date.fromisoformat(raw)
        except ValueError:
            errors[name] = t(name + "_error")
    start, end = dates.get("goal_start"), dates.get("goal_date")
    if not fields["goal_date"]:
        if fields["goal_length"].strip():
            term_errors = {}
            end = maturity_after_term({"term_length": fields["goal_length"], "term_unit": fields["goal_unit"]},
                                      start, term_errors, t)
            for name, message in term_errors.items():
                errors[name.replace("term_", "goal_", 1)] = message
        else:
            errors["goal_date"] = t("goal_missing_period")
    if errors or start is None or end is None or rate is None:
        return empty
    if end < start:
        errors["goal_date"] = t("goal_date_range", years=MAX_TERM_YEARS)
        return empty
    term = Term.between(start, end)
    if (term.months, term.days) > (MAX_TERM_MONTHS, 0):
        errors["goal_date"] = t("goal_date_range", years=MAX_TERM_YEARS)
        return empty

    target, initial = numbers["goal_amount"], numbers["goal_initial"]
    plan = RatePlan(rate, "")
    monthly = required_monthly_deposit(target, initial, term, plan, currency)
    if monthly is None:
        errors["goal_date"] = t("goal_no_payments")
        return empty
    final = calculate(initial, monthly, term, plan, "compound", currency)[-1]
    money = currency.money
    focus = ' autofocus tabindex="-1"' if submitted else ""
    return f'''
      <section class="balance" aria-labelledby="balance-title">
        <h2 id="balance-title"{focus}>{t("goal_monthly")}</h2>
        <p class="total">{money(monthly)}</p>
        <p class="result-rate">{t("result_term", term=term.describe(t))}</p>
        <dl class="breakdown">
          <div><dt>{t("target_amount")}</dt><dd>{money(target)}</dd></div>
          <div><dt>{t("goal_projected", date=readable_date(end, t))}</dt><dd>{money(final.balance)}</dd></div>
          <div><dt>{t("goal_payments")}</dt><dd>{term.months if monthly else 0}</dd></div>
          <div><dt>{t("earned")}</dt><dd>{money(final.interest)}</dd></div>
        </dl>
      </section>'''


def render(fields: dict[str, str], submitted: bool = False, *, template: Template = PAGE) -> bytes:
    monthly_enabled = fields.get("monthly_enabled", "1" if fields.get("monthly") else "0") == "1"
    withdrawal_enabled = fields.get("withdrawal_enabled", "1" if fields.get("withdrawal_date") else "0") == "1"
    fields = {**DEFAULTS, **fields}
    savings_fields = dict(fields,
                          monthly=fields["monthly"] if monthly_enabled else "",
                          withdrawal_date=fields["withdrawal_date"] if withdrawal_enabled else "")
    language = fields["language"] if fields["language"] in LANGUAGES else "en"
    t = partial(translate, language)
    view = fields["view"] if fields["view"] in VIEWS else "savings"
    code = fields.get("currency") or DEFAULT_CURRENCY.code
    currency = CURRENCIES.get(code, DEFAULT_CURRENCY)
    numbers, errors = read_numbers(savings_fields, currency, t) if view == "savings" else ({}, {})
    if code not in CURRENCIES:
        errors["currency"] = t("currency_error")
    method = fields["method"]
    payout = fields.get("payout") or DEFAULTS["payout"]
    if view == "savings" and method not in METHODS:
        errors["method"] = t("method_error")
    if view == "savings" and payout not in PAYOUTS:
        errors["payout"] = t("payout_error")
    if payout not in PAYOUTS:
        payout = DEFAULTS["payout"]
    if method not in METHODS:
        method = DEFAULTS["method"]
    if view == "goal":
        maturity = None
        results = render_goal(fields, currency, numbers, errors, submitted, t)
    else:
        dates = read_dates(savings_fields, errors, t)
        maturity = dates.get("maturity_date")
        term = read_term(dates, errors, t)
        if submitted and withdrawal_enabled and not savings_fields["withdrawal_date"]:
            errors["withdrawal_date"] = t("withdrawal_invalid")
        if submitted and term is None and not errors:
            errors["withdrawal_date"] = t("missing_period")
        plan = read_rate_plan(numbers, dates, term, errors, t, language) if term is not None else None
        if errors or term is None or plan is None:
            results = f'<section class="card empty"><h2>{t("your_savings")}</h2><p>{t("empty")}</p></section>'
        else:
            checkpoints = calculate(numbers["initial"], numbers["monthly"], term, plan, method, currency, payout)
            results = render_results(checkpoints, term, plan, method, submitted, currency, payout, t)
    data = {name: escape(value, quote=True) for name, value in fields.items()}
    data["language"] = language
    data.update({f"ui_{key}": escape(message) for key, message in TRANSLATIONS[language].items()})
    data["view"] = view
    data["results"] = results
    data["monthly_checked"] = " checked" if monthly_enabled else ""
    data["withdrawal_checked"] = " checked" if withdrawal_enabled else ""
    for option in VIEWS:
        data[f"{option}_hidden"] = "" if view == option else " hidden"
        data[f"{option}_current"] = ' aria-current="page"' if view == option else ""
        data[f"{option}_required"] = " required" if view == option else ""
    if view == "goal":
        for key, translation in {"title": "goal_page", "subtitle": "goal_subtitle",
                                 "details": "goal_details", "calculate": "goal_calculate",
                                 "method_note": "goal_note"}.items():
            data[f"ui_{key}"] = escape(t(translation))
    data["client_translations"] = json.dumps({key: t(key) for key in CLIENT_MESSAGES}).replace("<", "\\u003c")
    current_language = ' aria-current="true"'
    data["language_links"] = "\n".join(
        f'<a href="/?view={view}&amp;lang={code}" data-language="{code}" lang="{code}" '
        f'aria-label="{label}" title="{label}"{current_language if code == language else ""}>'
        f'<span class="flag flag-{code}" aria-hidden="true"></span></a>'
        for code, label in LANGUAGES.items()
    )
    data["maturity_date"] = maturity.isoformat() if maturity is not None else ""
    for field in ("term_unit", "goal_unit"):
        data[f"{field}_options"] = "\n".join(
            f'<option value="{unit}" data-months="{months}" data-max="{MAX_TERM_MONTHS // months}"'
            f'{" selected" if unit == fields[field] else ""}>{t(unit + "_option")}</option>'
            for unit, months in TERM_UNITS.items()
        )
    data["currency"] = currency.code
    data["amount_inputmode"] = "decimal" if currency.places else "numeric"
    data["amount_help"] = t("amount_help", code=currency.code, example=currency.example)
    data["currency_options"] = "\n".join(
        f'<option value="{option.code}" data-grouping="{option.grouping}" data-decimal="{option.decimal}" '
        f'data-places="{option.places}" data-locale="{option.locale}" data-example="{option.example}"'
        f'{" selected" if option == currency else ""}>{option.code} — {t(option.code)}</option>'
        for option in CURRENCIES.values()
    )
    for option in PAYOUTS:
        data[f"payout_{option}_checked"] = " checked" if payout == option else ""
    for name in (*AMOUNT_FIELDS, *GOAL_AMOUNT_FIELDS):
        if name in numbers and fields[name].strip() and (name != "monthly" or monthly_enabled):
            data[name] = currency.amount(numbers[name])
    for name in DEFAULTS:
        data[f"{name}_invalid"] = ' aria-invalid="true"' if name in errors else ""
        data[f"{name}_error"] = errors.get(name, "")
    for option in METHODS:
        data[f"{option}_checked"] = " checked" if method == option else ""
    data["status"] = ""
    if errors:
        focus = ' tabindex="-1" autofocus' if submitted else ""
        data["status"] = f'<p class="form-error" role="alert"{focus}>{t("check_fields")}</p>'
    return template.substitute(data).encode("utf-8")


def readable_date(day: date, t=english) -> str:
    month = t("month_names").split()[day.month - 1]
    return t("date_format", day=day.day, month=month, year=day.year)


def render_results(checkpoints: list[Checkpoint], term: Term, plan: RatePlan, method: str, submitted: bool,
                   currency: Currency, payout: str, t=english) -> str:
    money = currency.money
    final = checkpoints[-1]
    with localcontext() as context:
        context.prec = 80
        before_withdrawal = final.interest_paid - final.payment
        at_withdrawal = final.balance - before_withdrawal
    last_index = len(checkpoints) - 1
    final_date = readable_date(final.day, t)
    points = []
    rows = []
    for point in checkpoints:
        label = readable_date(point.day, t)
        points.append({"days": (point.day - term.start).days, "label": label,
                       "balance": str(point.balance), "deposited": str(point.deposited),
                       "interest": str(point.interest),
                       "amounts": [money(point.balance), money(point.deposited), money(point.interest),
                                   money(point.interest_paid)]})
        rows.append(
            f'<tr><th scope="row"><time datetime="{point.day.isoformat()}">{label}</time></th>'
            f'<td>{money(point.deposited)}</td><td>{money(point.interest)}</td>'
            f'<td>{money(point.payment)}</td><td>{money(point.balance)}</td></tr>'
        )
    focus = ' autofocus tabindex="-1"' if submitted else ""
    disabled = " disabled" if not last_index else ""
    effective_method = t(method if payout == "end" else "simple")
    return f'''
      <section class="balance" aria-labelledby="balance-title">
        <h2 id="balance-title"{focus}>{t("balance_heading", date=final_date)}</h2>
        <p class="total">{money(final.balance)}</p>
        <p class="result-method">{effective_method} <span aria-hidden="true">·</span> <span class="result-term">{t("result_term", term=term.describe(t))}</span></p>
        <p class="result-rate">{plan.description}<br>{t("payout_" + payout)}</p>
        <dl class="breakdown">
          <div><dt><span class="dot deposit"></span>{t("deposited")}</dt><dd>{money(final.deposited)}</dd></div>
          <div><dt><span class="dot interest"></span>{t("earned")}</dt><dd>{money(final.interest)}</dd></div>
          <div><dt>{t("before")}</dt><dd>{money(before_withdrawal)}</dd></div>
          <div><dt>{t("at_withdrawal")}</dt><dd>{money(at_withdrawal)}</dd></div>
        </dl>
      </section>
      <section class="card growth" aria-labelledby="growth-title">
        <h2 id="growth-title">{t("growth")}</h2>
        <div class="growth-chart" data-currency="{currency.code}" hidden>
          <fieldset class="chart-views">
            <legend class="visually-hidden">{t("chart_view")}</legend>
            <label><input type="radio" name="chart-view" value="total" checked> {t("total_value")}</label>
            <label><input type="radio" name="chart-view" value="interest"> {t("interest_only")}</label>
          </fieldset>
          <div class="legend" data-total-legend aria-hidden="true">
            <span><i class="line-key balance-key"></i>{t("total_value")}</span>
            <span><i class="line-key deposit-key"></i>{t("deposited")}</span>
          </div>
          <div class="legend" data-interest-legend aria-hidden="true" hidden>
            <span><i class="line-key interest-key"></i>{t("earned")}</span>
          </div>
          <p class="chart-scale" aria-hidden="true"></p>
          <canvas class="chart" aria-hidden="true"></canvas>
          <label class="chart-date" for="chart-date">{t("explore")} <span class="selected-date">{final_date}</span></label>
          <input id="chart-date" type="range" min="0" max="{last_index}" value="{last_index}" aria-valuetext="{final_date}"{disabled}>
          <dl class="chart-values" aria-live="polite">
            <div><dt>{t("total_value")}</dt><dd>{money(final.balance)}</dd></div>
            <div><dt>{t("deposited")}</dt><dd>{money(final.deposited)}</dd></div>
            <div><dt>{t("earned")}</dt><dd>{money(final.interest)}</dd></div>
            <div><dt>{t("paid")}</dt><dd>{money(final.interest_paid)}</dd></div>
          </dl>
          <script type="application/json" class="growth-data">{json.dumps(points)}</script>
        </div>
        <details>
          <summary>{t("view_breakdown")}</summary>
          <div class="table-wrap" tabindex="0" role="region" aria-label="{t("breakdown_label")}">
            <table><thead><tr><th scope="col">{t("date")}</th><th scope="col">{t("deposited_short")}</th>
            <th scope="col">{t("total_interest")}</th><th scope="col">{t("interest_payment")}</th><th scope="col">{t("total_value")}</th></tr></thead>
            <tbody>{"".join(rows)}</tbody></table>
          </div>
        </details>
      </section>'''


class SavingsHandler(BaseHTTPRequestHandler):
    def log_request(self, code="-", size="-") -> None:
        if code != "-" and int(code) >= 400:
            super().log_request(code, size)

    def reply(self, status: int, content_type: str, body: bytes, language: Optional[str] = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        if language in LANGUAGES:
            self.send_header("Set-Cookie", f"savings_language={language}; Path=/; SameSite=Lax; Max-Age=31536000")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        request = urlsplit(self.path)
        if request.path == "/":
            cookie = SimpleCookie()
            try:
                cookie.load(self.headers.get("Cookie", ""))
            except CookieError:
                cookie.clear()
            preference = cookie.get("savings_language")
            fields = default_fields()
            query = parse_qs(request.query)
            view = query.get("view", [""])[0]
            if view in VIEWS:
                fields["view"] = view
            language = query.get("lang", [""])[0]
            if language in LANGUAGES:
                fields["language"] = language
            elif preference is not None and preference.value in LANGUAGES:
                fields["language"] = preference.value
            self.reply(200, "text/html; charset=utf-8", render(fields), language)
        elif self.path == "/style.css":
            self.reply(200, "text/css; charset=utf-8", STYLES)
        elif self.path == "/app.js":
            self.reply(200, "text/javascript; charset=utf-8", SCRIPTS)
        else:
            self.send_error(404)

    def do_POST(self) -> None:
        if self.path != "/":
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self.send_error(400)
            return
        if not 0 < length <= 4096:
            self.send_error(400)
            return
        if self.headers.get_content_type() != "application/x-www-form-urlencoded":
            self.send_error(415)
            return
        try:
            form = parse_qs(self.rfile.read(length).decode("ascii"), keep_blank_values=True, max_num_fields=len(DEFAULTS) + 3)
        except ValueError:
            self.send_error(400)
            return
        fields = {name: form.get(name, [""])[-1][:80] for name in DEFAULTS}
        requested_view = form.get("switch_view", [""])[0]
        if requested_view in VIEWS:
            fields["view"] = requested_view
        submitted = "change_language" not in form and "switch_view" not in form
        self.reply(200, "text/html; charset=utf-8", render(fields, submitted=submitted), fields["language"])


class SavingsServer(ThreadingHTTPServer):
    allow_reuse_address = os.name != "nt"

    def server_bind(self) -> None:
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def run_http() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Start the bank savings calculator.")
    parser.add_argument("--host", help="Address to listen on. Defaults to localhost for local use.")
    parser.add_argument("--port", type=int, default=os.environ.get("PORT"), help="Port to listen on. Defaults to PORT or 8000.")
    args = parser.parse_args()
    host = args.host or ("0.0.0.0" if "PORT" in os.environ else "127.0.0.1")
    port = 8000 if args.port is None else args.port
    if not 0 <= port <= 65535:
        parser.error("port must be between 0 and 65535")
    try:
        server = SavingsServer((host, port), SavingsHandler)
    except OSError as error:
        busy = error.errno == errno.EADDRINUSE or getattr(error, "winerror", None) in (10013, 10048)
        if not (busy and args.port is None and host == "127.0.0.1"):
            parser.exit(1, f"Cannot listen on {host}:{port}: {error}\n")
        print(f"Port {port} is unavailable. Using a free local port.", file=sys.stderr)
        try:
            server = SavingsServer((host, 0), SavingsHandler)
        except OSError as fallback_error:
            parser.exit(1, f"Cannot open a local server: {fallback_error}\n")
    with server:
        print(f"Open http://{host}:{server.server_port} in a browser. Press Ctrl+C to stop.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


def run_streamlit(streamlit) -> None:
    saved = getattr(streamlit.session_state.get("savings_calculator"), "fields", None)
    defaults = default_fields()
    fields = defaults if not isinstance(saved, dict) else {
        name: str(saved.get(name, value))[:80] for name, value in defaults.items()
    }
    language = fields["language"] if fields["language"] in LANGUAGES else "en"
    requested_view = saved.get("switch_view") if isinstance(saved, dict) else None
    if requested_view in VIEWS:
        fields["view"] = requested_view
    streamlit.set_page_config(page_title=translate(language, "goal_page" if fields["view"] == "goal" else "title"),
                              layout="wide")
    submitted = isinstance(saved, dict) and "change_language" not in saved and "switch_view" not in saved
    component = streamlit.components.v2.component(
        "savings_calculator",
        html='<div class="savings-host"></div>',
        css=STYLES.decode("utf-8"),
        js=SCRIPTS.decode("utf-8") + '''
export default function ({parentElement, data, setStateValue}) {
  const host = parentElement.querySelector('.savings-host');
  host.innerHTML = data;
  return mountSavings(host, fields => setStateValue('fields', fields));
}
''',
    )
    component(
        key="savings_calculator",
        data=render(fields, submitted=submitted, template=FRAGMENT).decode("utf-8"),
    )


if __name__ == "__main__":
    streamlit = sys.modules.get("streamlit")
    if streamlit is not None and streamlit.runtime.exists():
        run_streamlit(streamlit)
    else:
        run_http()
