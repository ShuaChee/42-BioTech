// Магнитная мешалка 42 BioTech: Arduino Nano (ATmega328P, 16 МГц) + A4988 + NEMA 17
// Библиотека: U8g2 (Arduino IDE → Менеджер библиотек).
// Прошивать по USB только при отключённых 24 В.
//
// Ручка: поворот меняет заданные обороты, нажатие запускает и останавливает.
// После подачи питания мотор всегда стоит, пока не нажата ручка.

#include <Wire.h>
#include <U8g2lib.h>

// ---- Подключение ----
const uint8_t PIN_STEP = 9;    // OC1A: импульсы делает Timer1, экран их не сбивает
const uint8_t PIN_DIR  = 8;
const uint8_t PIN_EN   = 7;    // 0 = драйвер включён
const uint8_t PIN_CLK  = 2;
const uint8_t PIN_DT   = 3;
const uint8_t PIN_SW   = 4;    // 0 = нажата

// ---- Настройки ----
const uint16_t PULSES_PER_REV = 1600;  // 200 шагов × 8 (MS1 = MS2 = 5 В, MS3 = GND)
const int   RPM_MIN   = 60;
const int   RPM_MAX   = 600;
const int   RPM_STEP  = 10;
const int   RPM_START = 100;           // задание после включения
const float ACCEL     = 30.0;          // разгон, об/мин за секунду: плавно, чтобы не сорвать якорь
const float DECEL     = 90.0;          // торможение
const float RPM_CREEP = 15.0;          // с этих оборотов стартуем и на них останавливаемся
const int8_t KNOB_DIR = 1;             // поставить -1, если ручка крутит «наоборот»
const uint8_t COUNTS_PER_CLICK = 4;    // 2, если для смены на 10 об/мин нужно два щелчка

// Экран 0,96" SSD1306. Если изображение сдвинуто на 2 точки, контроллер SH1106:
// замени SSD1306_128X64_NONAME на SH1106_128X64_NONAME.
U8G2_SSD1306_128X64_NONAME_1_HW_I2C oled(U8G2_R0, U8X8_PIN_NONE);

volatile int16_t knobCounts = 0;
volatile uint8_t knobState = 0;

int   setRpm = RPM_START;
float nowRpm = 0;
bool  running = false;
bool  pulsing = false;

void knobIsr() {
  static const int8_t T[16] = {0, -1, 1, 0, 1, 0, 0, -1, -1, 0, 0, 1, 0, 1, -1, 0};
  uint8_t s = (digitalRead(PIN_CLK) << 1) | digitalRead(PIN_DT);
  knobState = ((knobState << 2) | s) & 0x0F;
  knobCounts += T[knobState];
}

uint16_t topFor(float rpm) {
  // Вывод переключается раз за цикл таймера, поэтому на один импульс уходит два цикла.
  float hz = rpm * PULSES_PER_REV / 60.0;
  return (uint16_t)(F_CPU / (2.0 * hz) - 0.5);
}

void setPulses(float rpm) {
  uint16_t top = topFor(rpm);
  noInterrupts();
  if (!pulsing) {
    TCCR1B = 0;
    TCCR1A = 0;
    OCR1A = top;
    TCNT1 = 0;
    // Режим 15 (быстрый ШИМ, верх = OCR1A), переключение OC1A, делитель 1.
    // Новый OCR1A берётся только в конце цикла, поэтому смена скорости без рывка.
    TCCR1A = _BV(COM1A0) | _BV(WGM11) | _BV(WGM10);
    TCCR1B = _BV(WGM13) | _BV(WGM12) | _BV(CS10);
    pulsing = true;
  } else {
    OCR1A = top;
  }
  interrupts();
}

void stopPulses() {
  TCCR1B = 0;
  TCCR1A = 0;
  digitalWrite(PIN_STEP, LOW);
  digitalWrite(PIN_EN, HIGH);   // обмотки без тока: мотор и драйвер остывают
  pulsing = false;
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
    if (stable == LOW) running = !running;
  }
}

void updateMotor(float dt) {
  float goal = running ? setRpm : 0;
  if (running && !pulsing) {
    digitalWrite(PIN_EN, LOW);
    delay(2);                    // драйверу нужно время после включения
    nowRpm = RPM_CREEP;
    setPulses(nowRpm);
    return;
  }
  if (!pulsing) return;
  if (nowRpm < goal)      nowRpm = min(goal, nowRpm + ACCEL * dt);
  else if (nowRpm > goal) nowRpm = max(goal, nowRpm - DECEL * dt);
  if (!running && nowRpm <= RPM_CREEP) { nowRpm = 0; stopPulses(); return; }
  setPulses(nowRpm);
}

void draw() {
  char big[6], small[8];
  snprintf(big, sizeof big, "%d", running ? (int)(nowRpm + 0.5) : setRpm);
  snprintf(small, sizeof small, "%d", setRpm);
  oled.firstPage();
  do {
    oled.setFont(u8g2_font_logisoso32_tn);
    oled.drawStr(0, 38, big);
    oled.setFont(u8g2_font_6x12_t_cyrillic);
    oled.setCursor(86, 36); oled.print(F("об/мин"));
    oled.setCursor(0, 60);
    if (running)      { oled.print(F("ЗАДАНО ")); oled.print(small); }
    else if (pulsing) oled.print(F("ТОРМОЗИТ"));
    else              oled.print(F("СТОП: нажми ручку"));
    if (running && (int)(nowRpm + 0.5) != setRpm) oled.drawFrame(118, 50, 10, 10);
    else if (running) oled.drawBox(118, 50, 10, 10);
  } while (oled.nextPage());
}

void setup() {
  digitalWrite(PIN_EN, HIGH);    // сначала запрет, потом режим вывода
  pinMode(PIN_EN, OUTPUT);
  pinMode(PIN_STEP, OUTPUT);
  pinMode(PIN_DIR, OUTPUT);
  digitalWrite(PIN_DIR, LOW);
  pinMode(PIN_CLK, INPUT_PULLUP);
  pinMode(PIN_DT, INPUT_PULLUP);
  pinMode(PIN_SW, INPUT_PULLUP);
  knobState = (digitalRead(PIN_CLK) << 1) | digitalRead(PIN_DT);
  attachInterrupt(digitalPinToInterrupt(PIN_CLK), knobIsr, CHANGE);
  attachInterrupt(digitalPinToInterrupt(PIN_DT), knobIsr, CHANGE);
  // Адрес экрана 0x3C. Если экран молчит, раскомментируй строку для 0x3D:
  // oled.setI2CAddress(0x3D * 2);
  oled.begin();
  oled.enableUTF8Print();
  oled.setBusClock(400000);
}

void loop() {
  static uint32_t tMotor = millis(), tDraw = 0;
  readKnob();
  readButton();
  uint32_t t = millis();
  if (t - tMotor >= 20) { updateMotor((t - tMotor) / 1000.0); tMotor = t; }
  if (t - tDraw >= 200) { draw(); tDraw = t; }
}
