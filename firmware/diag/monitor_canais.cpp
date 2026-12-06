// Monitor dos 16 canais em tempo real (11 dB, sem LEDs).
// Usado para trocar fios entre canais e ver se o sinal acompanha o fio
// (problema no circuito) ou fica no pino (problema no ESP).
// Valores em mV; "SAT" = acima da faixa util do ADC (~3100 mV).
#include <Arduino.h>
#include <WiFi.h>

const uint8_t PD_PINS[16] = {1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17};
const int N_AMOSTRAS = 64;

float lerMv(int pino) {
  uint32_t s = 0;
  for (int i = 0; i < N_AMOSTRAS; i++) {
    s += analogReadMilliVolts(pino);
    delayMicroseconds(100);
  }
  return s / (float)N_AMOSTRAS;
}

void setup() {
  Serial.begin(115200);
  delay(1500);
  WiFi.mode(WIFI_OFF);
  btStop();
  analogReadResolution(12);
  analogSetAttenuation(ADC_11db);
  Serial.println("Monitor de canais (mV, 11 dB). SAT = acima de ~3100 mV");
}

void loop() {
  for (int c = 0; c < 16; c++) {
    const float mv = lerMv(PD_PINS[c]);
    if (mv > 3100) Serial.printf(" G%d=SAT", PD_PINS[c]);
    else Serial.printf(" G%d=%.0f", PD_PINS[c], mv);
  }
  Serial.println();
  delay(200);
}
