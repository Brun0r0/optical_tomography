// Diagnostico dos pinos G7 e G9: compara leituras em 11 dB e 0 dB.
// Fases alternadas: LEDs apagados (5 s) e todos acesos (5 s).
//
// Observacoes sobre o core Arduino-ESP32 3.x:
// - analogSetPinAttenuation() so tem efeito se o pino ja foi lido uma vez
//   (antes disso ele e ignorado com "Pin is not configured as analog channel").
// - analogReadMilliVolts() usa a calibracao da atenuacao GLOBAL (11 dB),
//   entao em 0 dB o mV calibrado fica errado. Em 0 dB usamos o bruto e
//   convertemos de forma aproximada (fundo de escala ~950 mV).
#include <Arduino.h>
#include <WiFi.h>
#include <FastLED.h>

const uint8_t PINOS[] = {7, 9};
const int N_PINOS = sizeof(PINOS) / sizeof(PINOS[0]);

#define DATA_PIN 21
#define NUM_LEDS 16
#define BRILHO 40
CRGB leds[NUM_LEDS];

const int N_AMOSTRAS = 64;
const float FUNDO_ESCALA_0DB_MV = 950.0f;  // aproximado, sem calibracao

// Media de N leituras brutas; opcionalmente tambem mV calibrado
void ler(int pino, float &bruto, float *mv) {
  uint32_t sRaw = 0, sMv = 0;
  for (int i = 0; i < N_AMOSTRAS; i++) {
    sRaw += analogRead(pino);
    if (mv) sMv += analogReadMilliVolts(pino);
    delayMicroseconds(200);
  }
  bruto = sRaw / (float)N_AMOSTRAS;
  if (mv) *mv = sMv / (float)N_AMOSTRAS;
}

void setup() {
  Serial.begin(115200);
  delay(1000);
  WiFi.disconnect(true);
  WiFi.mode(WIFI_OFF);
  btStop();

  FastLED.addLeds<WS2812, DATA_PIN, GRB>(leds, NUM_LEDS);
  FastLED.setBrightness(BRILHO);
  fill_solid(leds, NUM_LEDS, CRGB::Black);
  FastLED.show();

  analogReadResolution(12);
  analogSetAttenuation(ADC_11db);  // global (usada pela calibracao de mV)
  // Leitura inicial para registrar os pinos como canais ADC; sem isso
  // analogSetPinAttenuation() e ignorada.
  for (int i = 0; i < N_PINOS; i++) analogRead(PINOS[i]);

  Serial.println("Diagnostico G7/G9: 11 dB (mV calibrado) vs 0 dB (bruto, mV aprox.)");
  Serial.println("Fases: ESCURO (LEDs off) / LEDS ON");
}

void loop() {
  static uint32_t inicioFase = millis();
  static bool ligado = false;

  if (millis() - inicioFase >= 5000) {
    ligado = !ligado;
    fill_solid(leds, NUM_LEDS, ligado ? CRGB::White : CRGB::Black);
    FastLED.show();
    inicioFase = millis();
    delay(20);
  }

  Serial.printf("%-8s", ligado ? "LEDS ON" : "ESCURO");
  for (int i = 0; i < N_PINOS; i++) {
    const int p = PINOS[i];
    float raw11, mv11, raw0;

    analogSetPinAttenuation(p, ADC_11db);
    delayMicroseconds(50);
    ler(p, raw11, &mv11);

    analogSetPinAttenuation(p, ADC_0db);
    delayMicroseconds(50);
    ler(p, raw0, nullptr);
    const float mv0 = raw0 * FUNDO_ESCALA_0DB_MV / 4095.0f;

    Serial.printf(" | G%d 11dB: %6.1f (%4.0f mV)  0dB: %6.1f (~%3.0f mV)",
                  p, raw11, mv11, raw0, mv0);
  }
  Serial.println();
  delay(150);
}
