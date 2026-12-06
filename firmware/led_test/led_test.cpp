// Diagnostico da fita WS2812B (GPIO21, 16 LEDs), controlado pela serial.
// Nao le fotodiodos.
//
// No boot imprime o motivo do ultimo reset e um contador de boots: se o
// ESP reiniciar ao acender os LEDs (queda do 5 V), aparece "BROWNOUT".
//
// Comandos (um por linha):
//   b <0-255>        brilho global
//   c <r> <g> <b>    cor usada pelos comandos abaixo (padrao: branco)
//   n <k>            acende os k primeiros LEDs (0 = apaga)
//   i <idx>          acende so o LED idx (1..16)
//   off              apaga tudo
//   ?                estado atual
#include <Arduino.h>
#include <FastLED.h>
#include <esp_system.h>

#define DATA_PIN 21
#define NUM_LEDS 16

CRGB leds[NUM_LEDS];
CRGB cor = CRGB::White;
uint8_t brilho = 10;
int acesos = 0;  // ultimo estado aplicado, para o '?'
int unico = 0;

RTC_NOINIT_ATTR uint32_t contadorBoot;
RTC_NOINIT_ATTR uint32_t marcaBoot;

const char *motivoReset() {
  switch (esp_reset_reason()) {
    case ESP_RST_POWERON:  return "POWERON";
    case ESP_RST_BROWNOUT: return "BROWNOUT (queda de tensao!)";
    case ESP_RST_SW:       return "SOFTWARE";
    case ESP_RST_PANIC:    return "PANIC";
    case ESP_RST_INT_WDT:
    case ESP_RST_TASK_WDT:
    case ESP_RST_WDT:      return "WATCHDOG";
    case ESP_RST_USB:      return "USB";
    default:               return "OUTRO";
  }
}

// Corrente estimada da fita: ~20 mA por canal de cor em 255, ~1 mA por LED
// em repouso.
int correnteEstimadaMa() {
  uint32_t soma = 0;
  for (int i = 0; i < NUM_LEDS; i++) soma += leds[i].r + leds[i].g + leds[i].b;
  return NUM_LEDS + (int)(soma * 20UL / 255 * brilho / 255);
}

void aplicar() {
  FastLED.setBrightness(brilho);
  FastLED.show();
  Serial.printf("OK brilho=%u cor=(%u,%u,%u) acesos=%d unico=%d ~%d mA | boot#%lu motivo=%s ligado ha %lus\n",
                brilho, cor.r, cor.g, cor.b, acesos, unico, correnteEstimadaMa(),
                (unsigned long)contadorBoot, motivoReset(), millis() / 1000);
}

void acenderPrimeiros(int k) {
  k = constrain(k, 0, NUM_LEDS);
  fill_solid(leds, NUM_LEDS, CRGB::Black);
  fill_solid(leds, k, cor);
  acesos = k;
  unico = 0;
  aplicar();
}

void acenderUnico(int idx) {
  if (idx < 1 || idx > NUM_LEDS) {
    Serial.println("ERRO idx deve ser 1..16");
    return;
  }
  fill_solid(leds, NUM_LEDS, CRGB::Black);
  leds[idx - 1] = cor;
  acesos = 0;
  unico = idx;
  aplicar();
}

void processar(String linha) {
  linha.trim();
  if (linha.isEmpty()) return;
  int a = 0, b = 0, c = 0;
  const char *s = linha.c_str();

  if (linha == "off") {
    acenderPrimeiros(0);
  } else if (linha == "?") {
    aplicar();
  } else if (sscanf(s, "b %d", &a) == 1) {
    brilho = constrain(a, 0, 255);
    aplicar();
  } else if (sscanf(s, "c %d %d %d", &a, &b, &c) == 3) {
    cor = CRGB(constrain(a, 0, 255), constrain(b, 0, 255), constrain(c, 0, 255));
    Serial.printf("OK cor=(%u,%u,%u) (aplicada no proximo n/i)\n", cor.r, cor.g, cor.b);
  } else if (sscanf(s, "n %d", &a) == 1) {
    acenderPrimeiros(a);
  } else if (sscanf(s, "i %d", &a) == 1) {
    acenderUnico(a);
  } else {
    Serial.printf("ERRO comando desconhecido: %s\n", s);
  }
}

void setup() {
  Serial.begin(115200);
  if (marcaBoot != 0xC0FFEE) {
    marcaBoot = 0xC0FFEE;
    contadorBoot = 0;
  }
  contadorBoot++;

  FastLED.addLeds<WS2812B, DATA_PIN, GRB>(leds, NUM_LEDS);
  fill_solid(leds, NUM_LEDS, CRGB::Black);
  FastLED.setBrightness(brilho);
  FastLED.show();

  // Espera o monitor serial (USB CDC) por ate 3 s
  for (uint32_t t0 = millis(); !Serial && millis() - t0 < 3000;) delay(10);
  Serial.printf("\nBOOT #%lu motivo=%s\n", (unsigned long)contadorBoot, motivoReset());
  Serial.println("PRONTO (comandos: b, c, n, i, off, ?)");
}

void loop() {
  if (Serial.available()) processar(Serial.readStringUntil('\n'));
}
