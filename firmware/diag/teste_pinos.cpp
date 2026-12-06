// Teste de ligacao dos 16 pinos de leitura (sem mexer na placa).
//
// Para cada pino mede a tensao: sem pull, com pull-up interno (~45k) e com
// pull-down interno. Um pino ligado a saida do LM324 fica firme (a saida
// do amp-op vence o pull fraco); um pino solto segue o pull (~0 V / ~3.1 V).
// Curtos: pull-up em UM pino e pull-down em todos os outros; quem subir junto
// esta ligado a ele. Nenhum pino e configurado como saida, para nunca
// "brigar" com a saida de um LM324.
//
// GPIO18 nao esta ligado a nada: serve de controle do proprio metodo.
//
// Comandos (serial 115200): t = teste completo, r = leitura rapida.
#include <Arduino.h>
#include <FastLED.h>
#include <WiFi.h>
#include <driver/gpio.h>
#include <driver/rtc_io.h>

const uint8_t PINOS[] = {1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17};
const int N = sizeof(PINOS);
const uint8_t PINO_CONTROLE = 18;

const int DATA_PIN = 21;
const int NUM_LEDS = 16;
CRGB leds[NUM_LEDS];

enum Pull { NENHUM, SOBE, DESCE };

void pull(uint8_t p, Pull modo) {
  gpio_num_t g = (gpio_num_t)p;
  // gpio_* atua no pad digital; rtc_gpio_* no dominio RTC/analogico.
  // Aplicar os dois garante o efeito com o pino em modo ADC.
  gpio_pullup_dis(g);
  gpio_pulldown_dis(g);
  rtc_gpio_pullup_dis(g);
  rtc_gpio_pulldown_dis(g);
  if (modo == SOBE) { gpio_pullup_en(g); rtc_gpio_pullup_en(g); }
  if (modo == DESCE) { gpio_pulldown_en(g); rtc_gpio_pulldown_en(g); }
}

struct Medida { float media, minimo, maximo; };

Medida medir(uint8_t p, int amostras = 64) {
  float soma = 0, mn = 1e9, mx = -1e9;
  for (int i = 0; i < amostras; i++) {
    float v = analogReadMilliVolts(p);
    soma += v;
    mn = min(mn, v);
    mx = max(mx, v);
    delayMicroseconds(50);
  }
  return {soma / amostras, mn, mx};
}

Medida medirCom(uint8_t p, Pull modo) {
  pull(p, modo);
  delay(20);
  medir(p, 8);  // descarta transitorio
  Medida m = medir(p);
  pull(p, NENHUM);
  return m;
}

const char *classificar(float sem, float up, float down) {
  float delta = up - down;
  if (delta > 2000) return "SOLTO (segue o pull: fio/solda aberto)";
  if (down > 2800) return "PRESO EM 3,3V (curto com VCC?)";
  if (delta < 300) {
    if (sem < 100) return "LIGADO, saida ~0 V";
    if (sem > 1500 && sem < 2200) return "LIGADO, saida SATURADA no topo (~1,8 V)";
    return "LIGADO, saida intermediaria";
  }
  return "DUVIDOSO (pull altera parcialmente: ligacao fraca?)";
}

void leituraRapida() {
  Serial.println("pino   media    min    max  (mV, sem pull)");
  for (int i = 0; i < N; i++) {
    Medida m = medir(PINOS[i], 256);
    Serial.printf("G%-3d %7.0f %6.0f %6.0f\n", PINOS[i], m.media, m.minimo, m.maximo);
  }
}

// Teste digital: pull-up/pull-down + digitalRead (limiares ~0,8 V / ~2,5 V).
// Retorna quantas das 20 leituras deram 1 em cada modo.
void lerDigital(uint8_t p, int &altosComUp, int &altosComDown) {
  pinMode(p, INPUT_PULLUP);
  delay(5);
  altosComUp = 0;
  for (int i = 0; i < 20; i++) { altosComUp += digitalRead(p); delayMicroseconds(200); }
  pinMode(p, INPUT_PULLDOWN);
  delay(5);
  altosComDown = 0;
  for (int i = 0; i < 20; i++) { altosComDown += digitalRead(p); delayMicroseconds(200); }
  pinMode(p, INPUT);
  analogRead(p);  // pinMode desconectou o ADC; religa
}

void testeDigital() {
  int u, d;
  lerDigital(PINO_CONTROLE, u, d);
  Serial.printf("\n=== Teste digital (pull-up/pull-down) ===\nControle G18: com pull-up %d/20 em 1, com pull-down %d/20 em 1 -> %s\n",
                u, d, (u == 20 && d == 0) ? "METODO OK" : "METODO FALHOU");
  Serial.println("pino  sem_pull(mV)  up:1s  down:1s  diagnostico");
  for (int i = 0; i < N; i++) {
    uint8_t p = PINOS[i];
    Medida s = medir(p, 128);
    lerDigital(p, u, d);
    const char *diag;
    if (u == 20 && d == 0) diag = "SOLTO (segue o pull: fio/solda aberto)";
    else if (u == 0 && d == 0) diag = "LIGADO (saida baixa segura o pino)";
    else if (u == 20 && d == 20) diag = "LIGADO (saida alta segura o pino)";
    else diag = "INSTAVEL (tensao perto do limiar ou ligacao fraca)";
    Serial.printf("G%-3d %10.0f   %4d   %6d    %s\n", p, s.media, u, d, diag);
  }
  Serial.println("=== FIM ===");
}

// Resposta a luz: todos os LEDs brancos em brilhos crescentes; le os 16
// canais + G18 (suspeito) em cada nivel.
void testeLuz() {
  const uint8_t NIVEIS[] = {0, 30, 80, 160, 255, 0};
  const int NN = sizeof(NIVEIS);
  const int NC = N + 1;
  uint8_t canais[NC];
  for (int i = 0; i < N; i++) canais[i] = PINOS[i];
  canais[N] = PINO_CONTROLE;
  float v[NN][NC];

  Serial.println("\n=== Teste com luz (mV, media de 256 leituras) ===");
  Serial.print("brilho");
  for (int c = 0; c < NC; c++) Serial.printf("  G%-4d", canais[c]);
  Serial.println();
  for (int n = 0; n < NN; n++) {
    fill_solid(leds, NUM_LEDS, CRGB::White);
    FastLED.setBrightness(NIVEIS[n]);
    FastLED.show();
    delay(400);
    Serial.printf("%6u", NIVEIS[n]);
    for (int c = 0; c < NC; c++) {
      v[n][c] = medir(canais[c], 256).media;
      Serial.printf(" %6.0f", v[n][c]);
    }
    Serial.println();
  }
  FastLED.setBrightness(0);
  FastLED.show();

  Serial.println("\ncanal  escuro  max(255)  volta_escuro  diagnostico");
  for (int c = 0; c < NC; c++) {
    float escuro = v[0][c], cheio = v[4][c], volta = v[NN - 1][c];
    float pico = 0;
    for (int n = 0; n < NN; n++) pico = max(pico, v[n][c]);
    const char *d;
    if (cheio - escuro < 30) d = "NAO RESPONDE (curto c/ GND, fotodiodo/amp-op com defeito ou fora da luz)";
    else if (pico > 1500 && v[1][c] > 1500) d = "RESPONDE, mas SATURA ja no brilho 30 (Rf grande demais)";
    else if (pico > 1500) d = "RESPONDE, satura nos brilhos altos";
    else d = "RESPONDE a luz";
    Serial.printf("G%-4d %7.0f %9.0f %13.0f   %s\n", canais[c], escuro, cheio, volta, d);
  }
  Serial.println("=== FIM ===");
}

// Resposta no tempo: 3 s escuro, 1 s LEDs brancos (brilho 10), 5 s escuro.
// Uma linha a cada 100 ms com os 16 canais + G18. Mostra quanto tempo cada
// canal leva para subir e para voltar ao escuro.
void testeTempo() {
  const int NC = N + 1;
  uint8_t canais[NC];
  for (int i = 0; i < N; i++) canais[i] = PINOS[i];
  canais[N] = PINO_CONTROLE;

  Serial.println("\n=== Resposta no tempo (mV; LEDs ligados de t=3,0 a 4,0 s, brilho 10) ===");
  Serial.print("  t(s) L");
  for (int c = 0; c < NC; c++) Serial.printf(" G%-4d", canais[c]);
  Serial.println();

  fill_solid(leds, NUM_LEDS, CRGB::White);
  FastLED.setBrightness(0);
  FastLED.show();
  bool aceso = false;
  uint32_t t0 = millis();
  for (int k = 0; k < 90; k++) {
    while (millis() - t0 < (uint32_t)k * 100) {}
    uint32_t t = millis() - t0;
    bool deveAcender = t >= 3000 && t < 4000;
    if (deveAcender != aceso) {
      aceso = deveAcender;
      FastLED.setBrightness(aceso ? 10 : 0);
      FastLED.show();
    }
    Serial.printf("%6.1f %c", t / 1000.0, aceso ? '*' : ' ');
    for (int c = 0; c < NC; c++) Serial.printf(" %5.0f", medir(canais[c], 8).media);
    Serial.println();
  }
  FastLED.setBrightness(0);
  FastLED.show();
  Serial.println("=== FIM ===");
}

// Media por TEMPO (nao por numero de amostras): cobre varios periodos da
// PWM interna da WS2812B (~1 kHz), eliminando a oscilacao entre leituras.
float medirMs(uint8_t p, uint32_t ms) {
  float soma = 0;
  uint32_t n = 0, t0 = millis();
  while (millis() - t0 < ms) { soma += analogReadMilliVolts(p); n++; }
  return soma / n;
}

// Mapa LED x canal: acende um LED por vez (branco, brilho b) e le os 16
// canais, com G18 no lugar do G14 (G14 esta solto). '*' = saturado (>1700 mV).
const uint8_t CANAIS_MAPA[16] = {1, 2, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 18, 15, 16, 17};

void linhaMapa(const char *rotulo, uint32_t esperaMs) {
  delay(esperaMs);
  Serial.printf("%-6s", rotulo);
  for (int c = 0; c < 16; c++) {
    float v = medirMs(CANAIS_MAPA[c], 20);
    Serial.printf(" %5.0f%c", v, v > 1700 ? '*' : ' ');
  }
  Serial.println();
}

void testeMapa(int b) {
  Serial.printf("\n=== Mapa LED x canal (mV, branco, brilho %d, media 20 ms) ===\n", b);
  Serial.print("LED   ");
  for (int c = 0; c < 16; c++) Serial.printf("  G%-4d", CANAIS_MAPA[c]);
  Serial.println();

  fill_solid(leds, NUM_LEDS, CRGB::Black);
  FastLED.setBrightness(b);
  FastLED.show();
  linhaMapa("escuro", 500);
  for (int i = 0; i < NUM_LEDS; i++) {
    fill_solid(leds, NUM_LEDS, CRGB::Black);
    leds[i] = CRGB::White;
    FastLED.show();
    char r[8];
    snprintf(r, sizeof r, "L%d", i + 1);
    linhaMapa(r, 150);
  }
  fill_solid(leds, NUM_LEDS, CRGB::Black);
  FastLED.show();
  linhaMapa("esc+.5", 500);
  linhaMapa("esc+3", 2500);
  Serial.println("=== FIM ===");
}

// ---- Testes diferenciais (descontam a luz ambiente: anel aberto) ----
// Canais em ordem de fotodiodo FD1..FD16. FD12 (G14) esta com o fio aberto:
// 0 = nao lido. G18 nao entra (e so uma mistura de G17 e G8 por fuga).
const uint8_t GPIO_DO_FD[17] = {0, 7, 6, 5, 4, 2, 1, 15, 16, 17, 8, 13, 14, 12, 11, 10, 9};

void cabecalhoFD(const char *primeira) {
  Serial.printf("%-6s", primeira);
  for (int f = 1; f <= 16; f++) {
    char r[8];
    snprintf(r, sizeof r, "FD%d", f);
    Serial.printf(" %6s", r);
  }
  Serial.println();
  Serial.printf("%-6s", "");
  for (int f = 1; f <= 16; f++) {
    char r[8];
    if (GPIO_DO_FD[f]) snprintf(r, sizeof r, "G%d", GPIO_DO_FD[f]);
    else snprintf(r, sizeof r, "--");
    Serial.printf(" %6s", r);
  }
  Serial.println();
}

// Le todos os canais validos, media de 'ms' por canal. ordemReversa le de
// FD16 para FD1: se um canal "copia" o canal lido logo antes dele, a copia
// muda com a ordem (memoria do ADC); se for ligacao eletrica, nao muda.
bool ordemReversa = false;
void lerTodos(float v[17], uint32_t ms) {
  for (int k = 1; k <= 16; k++) {
    int f = ordemReversa ? 17 - k : k;
    v[f] = GPIO_DO_FD[f] ? medirMs(GPIO_DO_FD[f], ms) : 0;
  }
}

// Acende so o LED 'led' (1..16) com brilho b, ou apaga tudo se b == 0.
void acenderSo(int led, uint8_t b) {
  fill_solid(leds, NUM_LEDS, CRGB::Black);
  if (b) leds[led - 1] = CRGB::White;
  FastLED.setBrightness(b ? b : 1);
  FastLED.show();
}

// Uma medida diferencial: escuro (LED apagado) e aceso, devolve aceso - escuro.
// Tambem devolve o valor aceso absoluto (para ver saturacao, ~1800+ mV).
void medidaDif(int led, uint8_t b, float dif[17], float aceso[17], uint32_t ms) {
  float esc[17];
  acenderSo(led, 0);
  delay(300);
  lerTodos(esc, ms);
  acenderSo(led, b);
  delay(200);
  lerTodos(aceso, ms);
  for (int f = 1; f <= 16; f++) dif[f] = aceso[f] - esc[f];
}

void imprimirLinha(const char *rotulo, float dif[17], float aceso[17]) {
  Serial.printf("%-6s", rotulo);
  for (int f = 1; f <= 16; f++) {
    if (!GPIO_DO_FD[f]) { Serial.printf(" %6s", "--"); continue; }
    Serial.printf(" %5.0f%c", dif[f], aceso[f] > 1700 ? '*' : ' ');
  }
  Serial.println();
}

// Rampa fina de brilho para UM LED: mostra onde os fotodiodos vizinhos param
// de subir (saturacao) e passam a cair (entrada do LM324 abaixo de 0 V).
void testeRampa(int led) {
  const uint8_t NIVEIS[] = {1, 2, 3, 4, 5, 6, 8, 10, 12, 15, 20, 30};
  Serial.printf("\n=== Rampa do LED %d (mV aceso-escuro, media 40 ms, '*'=saturado) ===\n", led);
  Serial.printf("Vizinhos: FD%d e FD%d\n", led == 1 ? 16 : led - 1, led);
  cabecalhoFD("brilho");
  float dif[17], aceso[17];
  for (uint8_t b : NIVEIS) {
    medidaDif(led, b, dif, aceso, 40);
    char r[8];
    snprintf(r, sizeof r, "%u", b);
    imprimirLinha(r, dif, aceso);
  }
  acenderSo(led, 0);
  Serial.println("=== FIM ===");
}

// Mapa diferencial LED x fotodiodo, media longa (ms por canal).
void testeMapaDif(int b, uint32_t ms) {
  Serial.printf("\n=== Mapa diferencial (mV aceso-escuro, brilho %d, media %lu ms, '*'=saturado) ===\n",
                b, (unsigned long)ms);
  Serial.println("FD_k fica entre LED_k e LED_k+1; de frente para LED_k+8 e LED_k+9.");
  cabecalhoFD("LED");
  float dif[17], aceso[17];
  for (int led = 1; led <= 16; led++) {
    medidaDif(led, b, dif, aceso, ms);
    char r[8];
    snprintf(r, sizeof r, "L%d", led);
    imprimirLinha(r, dif, aceso);
  }
  acenderSo(1, 0);
  Serial.println("=== FIM ===");
}

void testeCompleto() {
  Serial.println("\n=== 1) Controle do metodo (GPIO18, nada ligado) ===");
  Medida cu = medirCom(PINO_CONTROLE, SOBE), cd = medirCom(PINO_CONTROLE, DESCE);
  bool metodoOk = cu.media > 2500 && cd.media < 300;
  Serial.printf("G18 pull-up=%.0f mV pull-down=%.0f mV -> %s\n", cu.media, cd.media,
                metodoOk ? "METODO OK" : "METODO FALHOU (resultado abaixo nao confiavel)");

  Serial.println("\n=== 2) Ligacao de cada pino (mV) ===");
  Serial.println("pino  sem_pull  ruido(p-p)  pull-up  pull-down  diagnostico");
  for (int i = 0; i < N; i++) {
    uint8_t p = PINOS[i];
    Medida s = medirCom(p, NENHUM);
    Medida u = medirCom(p, SOBE);
    Medida d = medirCom(p, DESCE);
    Serial.printf("G%-3d %8.0f %10.0f %8.0f %10.0f   %s\n", p, s.media, s.maximo - s.minimo,
                  u.media, d.media, classificar(s.media, u.media, d.media));
  }

  Serial.println("\n=== 3) Curtos entre pinos ===");
  int curtos = 0;
  for (int a = 0; a < N; a++) {
    // Linha de base: todos com pull-down.
    for (int j = 0; j < N; j++) pull(PINOS[j], DESCE);
    delay(20);
    float base[N];
    for (int j = 0; j < N; j++) base[j] = medir(PINOS[j], 16).media;

    pull(PINOS[a], SOBE);
    delay(20);
    for (int b = 0; b < N; b++) {
      if (b == a) continue;
      float v = medir(PINOS[b], 16).media;
      if (v - base[b] > 300) {
        Serial.printf("G%d -> G%d subiu %.0f -> %.0f mV: POSSIVEL CURTO\n", PINOS[a],
                      PINOS[b], base[b], v);
        curtos++;
      }
    }
  }
  for (int j = 0; j < N; j++) pull(PINOS[j], NENHUM);
  Serial.printf("%s\n", curtos ? "(ver curtos acima)" : "Nenhum curto detectado entre pinos soltos.");
  Serial.println("Obs.: curto entre dois pinos LIGADOS ao amp-op nao aparece aqui; sera visto no teste com luz.");
  Serial.println("=== FIM ===");
}

void setup() {
  Serial.begin(115200);
  for (uint32_t t0 = millis(); !Serial && millis() - t0 < 3000;) delay(10);
  WiFi.mode(WIFI_OFF);
  btStop();

  FastLED.addLeds<WS2812B, DATA_PIN, GRB>(leds, NUM_LEDS);
  FastLED.setDither(0);  // sem dithering: brilho baixo exato e estavel
  fill_solid(leds, NUM_LEDS, CRGB::Black);  // fita apagada durante o teste
  FastLED.show();

  analogReadResolution(12);
  analogSetAttenuation(ADC_11db);
  // Primeira leitura configura o ADC em cada pino; depois disso os pulls
  // sao alterados direto no hardware (pinMode desconectaria o ADC).
  for (int i = 0; i < N; i++) analogRead(PINOS[i]);
  analogRead(PINO_CONTROLE);

  Serial.println("PRONTO teste_pinos (t = teste completo, r = leitura rapida)");
}

// Monitor de estabilidade: ciclos continuos ate chegar qualquer byte.
// Por ciclo, acende LED 1, 5, 9 e 13 (um por vez, brilho 60) e soma a
// resposta diferencial de cada canal; 4 LEDs espalhados garantem que nenhum
// canal fique so com LEDs do seu ponto cego. Tambem envia o nivel no escuro
// (media dos 4 escuros): mau contato aparece em qualquer um dos dois.
// Linha: "S d1..d16 | e1..e16" (mV, fotodiodo 1 a 16), ~2,3 s por ciclo.
void monitorEstabilidade() {
  const int LEDS_MON[4] = {1, 5, 9, 13};
  const uint8_t BRILHO = 60;
  const uint32_t MS = 10;  // 10 ms cobre varios periodos do PWM do LED
  Serial.println("MONITOR iniciado (envie qualquer tecla para parar)");
  while (!Serial.available()) {
    float soma[17] = {0}, escuro[17] = {0}, esc[17], ac[17];
    for (int i = 0; i < 4; i++) {
      acenderSo(LEDS_MON[i], 0);
      delay(150);
      lerTodos(esc, MS);
      acenderSo(LEDS_MON[i], BRILHO);
      delay(100);
      lerTodos(ac, MS);
      for (int f = 1; f <= 16; f++) {
        soma[f] += ac[f] - esc[f];
        escuro[f] += esc[f] / 4;
      }
    }
    Serial.print("S");
    for (int f = 1; f <= 16; f++) Serial.printf(" %.0f", soma[f]);
    Serial.print(" |");
    for (int f = 1; f <= 16; f++) Serial.printf(" %.0f", escuro[f]);
    Serial.println();
  }
  while (Serial.available()) Serial.read();
  acenderSo(1, 0);
  Serial.println("MONITOR parado");
}

void loop() {
  if (!Serial.available()) return;
  char c = Serial.read();
  if (c == 't') testeCompleto();
  else if (c == 'r') leituraRapida();
  else if (c == 'd') testeDigital();
  else if (c == 'l') testeLuz();
  else if (c == 'w') testeTempo();
  else if (c == 's') monitorEstabilidade();
  else if (c == 'm') {
    int b = Serial.parseInt();  // "m 20" -> brilho 20
    testeMapa(b > 0 && b <= 255 ? b : 20);
  }
  else if (c == 'p') {  // "p 4" -> rampa do LED 4
    int led = Serial.parseInt();
    if (led >= 1 && led <= 16) testeRampa(led);
  }
  else if (c == 'o') {  // alterna a ordem de leitura dos canais
    ordemReversa = !ordemReversa;
    Serial.printf("OK ordem %s\n", ordemReversa ? "REVERSA (FD16->FD1)" : "NORMAL (FD1->FD16)");
  }
  else if (c == 'q') {  // "q 5" -> mapa diferencial com brilho 5
    int b = Serial.parseInt();
    Serial.printf("(ordem de leitura %s)\n", ordemReversa ? "REVERSA" : "NORMAL");
    testeMapaDif(b > 0 && b <= 255 ? b : 5, 60);
  }
}
