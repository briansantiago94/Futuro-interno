"""Clasificación de fichadas en entrada o salida.

Ninguna señal decide sola. Para cada persona se evalúa la secuencia completa
de fichadas y se elige la interpretación con menos penalizaciones:

* el orden: entradas y salidas se alternan; una entrada sin salida o una
  salida sin entrada cuesta caro;
* el horario asignado: una entrada lejos de la hora de entrada, o una salida
  lejos de la hora de salida, suma penalización;
* la duración: un turno mucho más largo que la jornada suma penalización, y
  pasado un límite no puede cerrarse;
* el botón del reloj, cuando llegó: contradecirlo suma penalización, pero
  menos que romper el orden, así que un botón mal apretado se corrige;
* la corrección manual de un encargado, que manda sobre todo lo demás.

Como se optimiza la secuencia entera, un error suelto (un botón mal apretado,
una salida olvidada, un día más largo) queda en ese día y no invierte los
siguientes. Las fichadas cuya interpretación gana por poco margen se marcan
para revisar.
"""
from dataclasses import dataclass, field
from datetime import timedelta

from django.utils import timezone

from .attendance_schedule import schedule_for, scheduled_datetimes, schedules

ENTRY = "entry"
EXIT = "exit"
DUPLICATE = "duplicate"
LABELS = (ENTRY, EXIT, DUPLICATE)

INF = float("inf")

# Penalizaciones, en puntos. Una hora de desvío del horario vale poco; romper
# la alternancia entrada/salida vale bastante más.
MISSING = 3.0
BUTTON = 2.0
DUPLICATE_COST = 0.5
SCHEDULE_SLACK_HOURS = 1.0
ENTRY_PER_HOUR = 0.3
EXIT_EARLY_PER_HOUR = 0.3
EXIT_LATE_PER_HOUR = 0.15
SCHEDULE_CAP = 2.5
LONG_SHIFT_SLACK = timedelta(hours=2)
# Crece con el cuadrado del exceso: 2 h de más casi no cuestan, 8 h de más son muy raras.
LONG_SHIFT_PER_HOUR2 = 0.08
# Pasado este exceso sobre la jornada, una entrada ya no se cierra con una salida normal.
MAX_EXTRA_DURATION = timedelta(hours=12)
DUPLICATE_WINDOW = timedelta(minutes=15)
REVIEW_MARGIN = 1.0
# Sin jornada cargada (ID desconocido) se asume una jornada genérica.
UNKNOWN_PERSON_DURATION = timedelta(hours=10)
# Si una persona tiene al menos estas fichadas con botón y todas dicen lo mismo,
# el reloj no distingue botones para ella y la señal se ignora.
UNIFORM_BUTTON_MIN = 4

LABEL_TEXT = {ENTRY: "Entrada", EXIT: "Salida"}

# Estados del reloj ZKTeco: 0 entrada, 1 salida, 2 salida a descanso,
# 3 regreso de descanso, 4 entrada horas extra, 5 salida horas extra.
DEVICE_CODES = {0: ENTRY, 1: EXIT, 2: EXIT, 3: ENTRY, 4: ENTRY, 5: EXIT}


def device_state_from_code(code):
    """Traduce el código de estado del reloj; vacío si no se conoce."""
    try:
        return DEVICE_CODES.get(int(code), "")
    except (TypeError, ValueError):
        return ""


@dataclass
class Decision:
    label: str
    note: str = ""
    needs_review: bool = False
    button_corrected: bool = False


@dataclass
class Classification:
    decisions: list
    pairs: list = field(default_factory=list)


def hours(delta):
    return delta.total_seconds() / 3600


class _Context:
    """Precalcula, para cada fichada, cuánto cuesta cada interpretación."""

    def __init__(self, punches, staff_member, now, definitions):
        self.punches = punches
        self.staff_member = staff_member
        self.now = now
        self.definitions = definitions
        self.times = [punch.punched_at for punch in punches]
        self.local = [timezone.localtime(when) for when in self.times]
        self.use_button = self._button_is_informative()
        self.entry_cost = [self._entry_cost(index) for index in range(len(punches))]
        self.exit_cost = [self._exit_cost(index) for index in range(len(punches))]
        self.duration = [self._expected_duration(index) for index in range(len(punches))]

    def _button_is_informative(self):
        states = [punch.device_state for punch in self.punches if getattr(punch, "device_state", "")]
        return not (len(states) >= UNIFORM_BUTTON_MIN and len(set(states)) == 1)

    def _schedule(self, work_date):
        return schedule_for(self.staff_member, work_date, definitions=self.definitions)

    def _candidates(self, index):
        day = self.local[index].date()
        for work_date in (day - timedelta(days=1), day, day + timedelta(days=1)):
            yield scheduled_datetimes(work_date, self._schedule(work_date))

    def _entry_cost(self, index):
        when = self.local[index]
        if self.staff_member is None:
            from .attendance_import import is_normal_entry_time
            return 0.0 if is_normal_entry_time(self.times[index]) else 1.0
        deviation = min(abs(hours(when - expected_entry)) for expected_entry, _ in self._candidates(index))
        return min(SCHEDULE_CAP, max(0.0, deviation - SCHEDULE_SLACK_HOURS) * ENTRY_PER_HOUR)

    def _exit_cost(self, index):
        when = self.local[index]
        if self.staff_member is None:
            return 0.0
        best = INF
        for _, expected_exit in self._candidates(index):
            offset = hours(when - expected_exit)
            rate = EXIT_LATE_PER_HOUR if offset > 0 else EXIT_EARLY_PER_HOUR
            best = min(best, max(0.0, abs(offset) - SCHEDULE_SLACK_HOURS) * rate)
        return min(SCHEDULE_CAP, best)

    def _expected_duration(self, index):
        if self.staff_member is None:
            return UNKNOWN_PERSON_DURATION
        expected_entry, expected_exit = scheduled_datetimes(self.local[index].date(), self._schedule(self.local[index].date()))
        return expected_exit - expected_entry

    def expired(self, entry_index, when):
        return when - self.times[entry_index] > self.duration[entry_index] + MAX_EXTRA_DURATION

    def button_cost(self, index, label):
        state = getattr(self.punches[index], "device_state", "")
        if not self.use_button or not state or label == DUPLICATE:
            return 0.0
        return 0.0 if state == label else BUTTON

    def allowed(self, index, label):
        manual = getattr(self.punches[index], "manual_type", "")
        if manual:
            return label == (DUPLICATE if manual == "ignore" else manual)
        if label == DUPLICATE:
            return index > 0 and self.times[index] - self.times[index - 1] < DUPLICATE_WINDOW
        return True

    def transitions(self, index, state):
        """Interpretaciones posibles de la fichada `index` si antes quedó abierta `state`."""
        when = self.times[index]
        result = []
        if self.allowed(index, DUPLICATE):
            result.append((DUPLICATE, state, DUPLICATE_COST))
        if self.allowed(index, ENTRY):
            cost = self.entry_cost[index] + self.button_cost(index, ENTRY)
            if state is not None:
                cost += MISSING  # la entrada abierta queda sin salida
            result.append((ENTRY, index, cost))
        if self.allowed(index, EXIT):
            cost = self.exit_cost[index] + self.button_cost(index, EXIT)
            if state is None:
                cost += MISSING  # salida sin entrada
            elif self.expired(state, when):
                # Salida días después de la entrada: se acepta como último recurso,
                # porque equivale a una entrada sin salida y una salida sin entrada.
                cost += 2 * MISSING
            else:
                elapsed = when - self.times[state]
                if elapsed < DUPLICATE_WINDOW:
                    # Un turno de minutos no existe, salvo que un encargado lo haya marcado así.
                    cost = cost + 2 * MISSING if getattr(self.punches[index], "manual_type", "") else INF
                else:
                    over = elapsed - (self.duration[state] + LONG_SHIFT_SLACK)
                    cost += max(0.0, hours(over)) ** 2 * LONG_SHIFT_PER_HOUR2
            if cost < INF:
                result.append((EXIT, None, cost))
        return result

    def end_cost(self, state):
        if state is None or not self.expired(state, self.now):
            return 0.0  # turno en curso
        return MISSING


def classify(punches, staff_member=None, *, now=None, definitions=None):
    """Devuelve una decisión por fichada (en el mismo orden) y los turnos armados."""
    if not punches:
        return Classification([])
    context = _Context(punches, staff_member, now or timezone.now(), definitions or schedules())
    count = len(punches)

    # Hacia adelante: costo mínimo para llegar a cada estado y de dónde se vino.
    forward = [{None: (0.0, None, None)}]
    for index in range(count):
        layer = {}
        for state, (cost, _, _) in forward[-1].items():
            for label, new_state, step in context.transitions(index, state):
                total = cost + step
                if total < layer.get(new_state, (INF,))[0]:
                    layer[new_state] = (total, state, label)
        forward.append(layer)

    # Hacia atrás: costo mínimo desde cada estado hasta el final.
    backward = [None] * (count + 1)
    backward[count] = {state: context.end_cost(state) for state in forward[count]}
    for index in range(count - 1, -1, -1):
        layer = {}
        for state in forward[index]:
            best = INF
            for _, new_state, step in context.transitions(index, state):
                best = min(best, step + backward[index + 1].get(new_state, INF))
            layer[state] = best
        backward[index] = layer

    final_state = min(forward[count], key=lambda state: forward[count][state][0] + backward[count][state])
    optimum = forward[count][final_state][0] + backward[count][final_state]

    labels = [None] * count
    states_before = [None] * count
    state = final_state
    for index in range(count, 0, -1):
        _, previous, label = forward[index][state]
        labels[index - 1] = label
        states_before[index - 1] = previous
        state = previous

    decisions = []
    for index, label in enumerate(labels):
        alternatives = {}
        for previous, (cost, _, _) in forward[index].items():
            for other, new_state, step in context.transitions(index, previous):
                total = cost + step + backward[index + 1].get(new_state, INF)
                alternatives[other] = min(alternatives.get(other, INF), total)
        margin = min((total for other, total in alternatives.items() if other != label), default=INF) - optimum
        decisions.append(_decision(context, index, label, margin))

    return Classification(decisions, _pairs(context, labels, states_before, final_state))


def _decision(context, index, label, margin):
    punch = context.punches[index]
    manual = getattr(punch, "manual_type", "")
    if manual:
        text = "Ignorada" if manual == "ignore" else LABEL_TEXT[manual]
        who = getattr(punch, "manual_by_name", "")
        return Decision(label, f"Corregida a mano: {text}" + (f" ({who})." if who else "."))
    if label == DUPLICATE:
        return Decision(label, "Fichada repetida en pocos minutos: no se cuenta.")
    state = getattr(punch, "device_state", "")
    corrected = bool(context.use_button and state and state != label)
    notes = []
    if corrected:
        notes.append(f"Se apretó {LABEL_TEXT[state]}; se tomó como {LABEL_TEXT[label]} por el orden y el horario.")
    review = margin < REVIEW_MARGIN
    if review:
        notes.append("Dudosa: revisar si es entrada o salida.")
    return Decision(label, " ".join(notes), review, corrected)


def _pairs(context, labels, states_before, final_state):
    """Arma los turnos con el mismo formato que usa la reconstrucción de días."""
    from .attendance_import import expected_exit_datetime

    punches = context.punches
    pairs = []
    for index, label in enumerate(labels):
        previous = states_before[index]
        punch = punches[index]
        if label == ENTRY and previous is not None:
            entry = punches[previous]
            pairs.append({
                "entry": entry, "exit": None, "estimated_exit": True,
                "exit_at": expected_exit_datetime(entry, context.staff_member),
            })
        elif label == EXIT and previous is None:
            pairs.append({"entry": None, "exit": punch})
        elif label == EXIT and context.expired(previous, punch.punched_at):
            pairs.append({"entry": punches[previous], "exit": punch, "exit_at": punch.punched_at, "delayed_exit": True})
        elif label == EXIT:
            pairs.append({"entry": punches[previous], "exit": punch})
    if final_state is not None:
        pairs.append({"entry": punches[final_state], "exit": None})
    return pairs
