// Орбитальный шейкер 42 BioTech: Arduino Nano (ATmega328P, 16 МГц) + ключ AOD4184 + мотор 775
// Библиотека: U8g2 (Arduino IDE → Менеджер библиотек).
// Прошивать по USB только при отключённых 24 В.
//
// Ручка: поворот меняет заданные обороты, нажатие запускает и останавливает.
// После подачи питания мотор всегда стоит, пока не нажата ручка.
// Нет импульсов датчика при включённом моторе: мотор отключается до следующего нажатия.

#include <Wire.h>
#include <U8g2lib.h>

// ---- Подключение ----
const uint8_t PIN_PWM  = 9;    // OC1A → вход PWM ключа, 10 кОм на GND
const uint8_t PIN_RPM  = 2;    // DO щелевого датчика
const uint8_t PIN_CLK  = 3;
const uint8_t PIN_DT   = 4;
const uint8_t PIN_SW   = 5;    // 0 = нажата

// ---- Настройки ----
// Частота ШИМ. 1000 Гц подходит почти любому модулю, но мотор может тихо пищать.
// Если на модуле НЕТ оптрона (чёрная микросхема на 4 ножки у входа), поставь 20000: писк уйдёт
// выше слышимого. После замены проверь пальцем через минуту, что ключ не греется.
const uint16_t PWM_HZ = 1000;

const uint8_t SLOTS     = 36;     // прорезей на диске = импульсов на оборот платформы
const int   RPM_MIN     = 40;
const int   RPM_MAX     = 200;
const int   RPM_STEP    = 5;
const int   RPM_START   = 60;     // задание после включения
const float RPM_LIMIT   = 260;    // выше: авария
const float RAMP        = 15.0;   // разгон, об/мин за секунду
const float DUTY_MAX    = 0.65;   // больше не даём никогда
const float DUTY_START  = 0.35;   // предел при трогании с места
const uint16_t START_MS = 1500;   // столько ждём первых импульсов
const uint16_t STALL_MS = 400;    // пауза импульсов = заклинило или датчик молчит
const float KF = 0.0020;          // предварительная подача на 1 об/мин (расчёт: 6:1, 12 В)
const float KP = 0.0020;
const float KI = 0.0030;
const int8_t KNOB_DIR = 1;        // -1, если ручка крутит «наоборот»
const uint8_t COUNTS_PER_CLICK = 4;

// Если изображение сдвинуто на 2 точки, замени SSD1306 на SH1106 в строке ниже.
U8G2_SSD1306_128X64_NONAME_1_HW_I2C oled(U8G2_R0, U8X8_PIN_NONE);

enum State : uint8_t { STOPPED, STARTING, RUNNING, FAULT_STALL, FAULT_SPEED };
State state = STOPPED;

volatile uint16_t pulses = 0;
volatile uint32_t lastPulseUs = 0;
volatile int16_t knobCounts = 0;
volatile uint8_t knobState = 0;

uint16_t pwmTop;
int   setRpm = RPM_START;
float goal = 0, rpm = 0, integral = 0, duty = 0;
uint32_t startedMs = 0;

void rpmIsr() {
  uint32_t t = micros();
  if (t - lastPulseUs < 2000) return;   // дребезг; при 260 об/мин период 6,4 мс
  lastPulseUs = t;
  pulses++;
}

ISR(PCINT2_vect) {
  static const int8_t T[16] = {0, -1, 1, 0, 1, 0, 0, -1, -1, 0, 0, 1, 0, 1, -1, 0};
  uint8_t s = (digitalRead(PIN_CLK) << 1) | digitalRead(PIN_DT);
  if (s == (knobState & 3)) return;
  knobState = ((knobState << 2) | s) & 0x0F;
  knobCounts += T[knobState];
}

void setDuty(float d) {
  duty = constrain(d, 0.0, DUTY_MAX);
  if (duty <= 0) {
    TCCR1A = _BV(WGM11);               // вывод отключён от таймера
    digitalWrite(PIN_PWM, LOW);
    return;
  }
  OCR1A = (uint16_t)(duty * pwmTop);
  TCCR1A = _BV(COM1A1) | _BV(WGM11);
}

void halt(State s) {
  setDuty(0);
  state = s;
  integral = goal = 0;
}

void measure() {
  static uint16_t n0 = 0;
  static uint32_t t0 = 0;
  noInterrupts();
  uint16_t n = pulses;
  uint32_t t = lastPulseUs;
  interrupts();
  uint32_t quiet = micros() - t;
  if (n != n0) {
    if (t - t0 < 500000UL) {
      float v = (uint16_t)(n - n0) * 60.0e6 / SLOTS / (t - t0);
      rpm += 0.5 * (v - rpm);
    }
    n0 = n;
    t0 = t;
  } else if ((int32_t)quiet > 300000L) {
    rpm = 0;
  }
}

void control(float dt) {
  if (state != STARTING && state != RUNNING) return;
  if (rpm > RPM_LIMIT) { halt(FAULT_SPEED); return; }

  uint32_t ms = millis() - startedMs;
  noInterrupts();
  uint32_t last = lastPulseUs;
  uint16_t n = pulses;
  interrupts();

  static uint16_t n0;
  if (state == STARTING) {
    if (ms < 30) n0 = n;
    if ((uint16_t)(n - n0) >= 4) {
      state = RUNNING;
      goal = max(rpm, 20.0f);
      integral = duty - KF * goal;
    } else if (ms > START_MS) {
      halt(FAULT_STALL);
    } else {
      setDuty(0.10 + (DUTY_START - 0.10) * min(1.0f, ms / 1000.0f));
    }
    return;
  }

  if ((int32_t)(micros() - last) > (int32_t)STALL_MS * 1000L) { halt(FAULT_STALL); return; }
  if (goal < setRpm) goal = min((float)setRpm, goal + RAMP * dt);
  else               goal = max((float)setRpm, goal - RAMP * dt);
  float e = goal - rpm;
  integral = constrain(integral + KI * e * dt, -0.2, 0.45);
  setDuty(max(0.02f, KF * goal + KP * e + integral));
}

void readKnob() {
  noInterrupts();
  int16_t clicks = knobCounts / COUNTS_PER_CLICK;
  knobCounts -= clicks * COUNTS_PER_CLICK;
  interrupts();
  if (clicks) setRpm = constrain(setRpm + KNOB_DIR * clicks * RPM_STEP, RPM_MIN, RPM_MAX);
}

void readButton() {
  static bool stable = HIGH, last = HIGH;
  static uint32_t since = 0;
  bool v = digitalRead(PIN_SW);
  if (v != last) { last = v; since = millis(); }
  if (v != stable && millis() - since > 30) {
    stable = v;
    if (stable != LOW) return;
    if (state == STARTING || state == RUNNING) halt(STOPPED);
    else if (state == STOPPED) { state = STARTING; startedMs = millis(); integral = 0; }
    else state = STOPPED;               // первое нажатие только снимает аварию
  }
}

void draw() {
  char big[6];
  bool on = state == STARTING || state == RUNNING;
  snprintf(big, sizeof big, "%d", on ? (int)(rpm + 0.5) : setRpm);
  oled.firstPage();
  do {
    oled.setFont(u8g2_font_logisoso32_tn);
    oled.drawStr(0, 38, big);
    oled.setFont(u8g2_font_6x12_t_cyrillic);
    oled.setCursor(86, 36); oled.print(F("об/мин"));
    oled.setCursor(0, 60);
    switch (state) {
      case STOPPED:     oled.print(rpm > 0 ? F("ОСТАНАВЛИВАЕТСЯ") : F("СТОП: нажми ручку")); break;
      case STARTING:    oled.print(F("ПУСК")); break;
      case RUNNING:     oled.print(F("ЗАДАНО ")); oled.print(setRpm); break;
      case FAULT_STALL: oled.print(F("! НЕТ ВРАЩЕНИЯ")); break;
      case FAULT_SPEED: oled.print(F("! СЛИШКОМ БЫСТРО")); break;
    }
  } while (oled.nextPage());
}

void setup() {
  digitalWrite(PIN_PWM, LOW);
  pinMode(PIN_PWM, OUTPUT);
  pinMode(PIN_RPM, INPUT_PULLUP);
  pinMode(PIN_CLK, INPUT_PULLUP);
  pinMode(PIN_DT, INPUT_PULLUP);
  pinMode(PIN_SW, INPUT_PULLUP);

  // Timer1: быстрый ШИМ, верх = ICR1, делитель 1
  pwmTop = F_CPU / PWM_HZ - 1;
  TCCR1B = 0;
  TCCR1A = _BV(WGM11);
  ICR1 = pwmTop;
  OCR1A = 0;
  TCCR1B = _BV(WGM13) | _BV(WGM12) | _BV(CS10);

  knobState = (digitalRead(PIN_CLK) << 1) | digitalRead(PIN_DT);
  PCMSK2 |= _BV(PCINT19) | _BV(PCINT20);
  PCICR |= _BV(PCIE2);
  attachInterrupt(digitalPinToInterrupt(PIN_RPM), rpmIsr, FALLING);

  // Адрес экрана 0x3C. Если экран молчит, раскомментируй строку для 0x3D:
  // oled.setI2CAddress(0x3D * 2);
  oled.begin();
  oled.enableUTF8Print();
  oled.setBusClock(400000);
  Wire.setWireTimeout(3000, true);      // сбой экрана не должен подвесить управление мотором
}

void loop() {
  static uint32_t tCtl = millis(), tDraw = 0;
  readKnob();
  readButton();
  uint32_t t = millis();
  if (t - tCtl >= 50) { measure(); control((t - tCtl) / 1000.0); tCtl = t; }
  if (t - tDraw >= 250) { draw(); tDraw = t; }
}
