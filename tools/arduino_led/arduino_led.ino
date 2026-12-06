// Lichterkette am Arduino Uno: echte LEDs statt der virtuellen Kette im Emulator.
//
//   python tools/emulator.py --arduino COM3                         (einfache Kette)
//   python tools/emulator.py --arduino COM3 --chain antiparallel    (zweiadrige Kette, beide Polungen)
//
// Der Emulator schickt 50x pro Sekunde eine Zeile "A B\n": Einschaltdauer von Hälfte A und
// Hälfte B in 1/10000 der PWM-Periode (Gamma schon eingerechnet, wie in der Firmware).
// Zum Ausprobieren ohne Emulator geht das auch im Seriellen Monitor (115200 Baud, Zeilenende
// "Neue Zeile"): "10000 0" = voll an, "500 0" = schwach, "5000 5000" = antiparallel beide Hälften.
//
// PWM wie die Firmware (firmware/main/lk_led.c): Timer1, 2 kHz.
//   Pin 9  (OC1A) = Hälfte A: high am Anfang jeder Periode
//   Pin 10 (OC1B) = Hälfte B: high am Ende jeder Periode (invertierter Ausgang)
// Die beiden Fenster überlappen nie, also polt sich die Kette in jeder Periode um.
//
// Anschluss:  Pin 9 -> 100 Ohm -> LED +      LED - -> Pin 10
// (100 Ohm halten den Strom bei ca. 20 mA, das verträgt ein Uno-Pin. Einzelne LED: 220 Ohm.)
// Ohne Daten (Emulator beendet, Kabel ab) gehen die LEDs nach 2 s aus.

const uint16_t TOP = 7999;               // 16 MHz / (TOP + 1) = 2 kHz
const uint32_t STEPS = 10000;            // Auflösung der Werte vom Emulator
const unsigned long TIMEOUT_MS = 2000;

char line[24];
uint8_t len = 0;
unsigned long lastRx = 0;
bool active = false;

uint16_t toTicks(long v) {
  if (v <= 0) return 0;
  if (v > (long)STEPS) v = STEPS;
  return (uint32_t)v * (TOP + 1UL) / STEPS;
}

void setA(uint16_t ticks) {
  if (ticks == 0) {                      // Ausgang abkoppeln -> Pin fest low (kein 1-Takt-Puls)
    TCCR1A &= ~(_BV(COM1A1) | _BV(COM1A0));
    return;
  }
  OCR1A = ticks - 1;                     // high für "ticks" Takte ab Periodenbeginn
  TCCR1A |= _BV(COM1A1);
}

void setB(uint16_t ticks) {
  if (ticks == 0) {
    TCCR1A &= ~(_BV(COM1B1) | _BV(COM1B0));
    return;
  }
  OCR1B = TOP - ticks;                   // invertiert: high für "ticks" Takte bis Periodenende
  TCCR1A |= _BV(COM1B1) | _BV(COM1B0);
}

void output(long a, long b) {
  uint16_t ta = toTicks(a), tb = toTicks(b);
  if (ta && tb) {                        // beide Hälften: je höchstens eine halbe Periode
    const uint16_t half = (TOP + 1) / 2;
    if (ta > half) ta = half;
    if (tb > half) tb = half;
  }
  setA(ta);
  setB(tb);
}

void setup() {
  pinMode(9, OUTPUT);
  pinMode(10, OUTPUT);
  digitalWrite(9, LOW);
  digitalWrite(10, LOW);
  // Timer1: Fast PWM, TOP = ICR1 (Mode 14), kein Vorteiler
  TCCR1A = _BV(WGM11);
  TCCR1B = _BV(WGM13) | _BV(WGM12) | _BV(CS10);
  ICR1 = TOP;
  Serial.begin(115200);
  Serial.println(F("lichterkette-arduino 1"));
}

void loop() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\r') continue;
    if (c != '\n') {
      if (len < sizeof(line) - 1) line[len++] = c;
      continue;
    }
    line[len] = 0;
    len = 0;
    char *end;
    long a = strtol(line, &end, 10);
    if (end == line) continue;           // keine Zahl
    long b = strtol(end, NULL, 10);
    output(a, b);
    lastRx = millis();
    active = true;
  }
  if (active && millis() - lastRx > TIMEOUT_MS) {
    output(0, 0);
    active = false;
  }
}
