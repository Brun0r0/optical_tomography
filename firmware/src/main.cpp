// Firmware de aquisicao do tomografo optico (ESP32-S3).
//
// Anel com 16 LEDs WS2812B (GPIO 21) intercalados com 16 fotodiodos BPW34,
// cada um com um amplificador de transimpedancia (LM324). O fotodiodo k fica
// entre o LED k e o LED k+1.
//
// Protocolo (texto, 115200, uma linha por comando, sem diferenciar maiusculas):
//   INFO                      versao, ordem fotodiodo -> GPIO, limites
//   CFG [CHAVE=VALOR ...]     parametros de coleta (sem argumentos: mostra)
//       BRILHO=0..255  COR=r,g,b  JANELA=ms  ESPERA=ms
//       ESCURO=LED|VARREDURA  LEDS=1-16 ou 1,3,5-8  LEITURA=RODIZIO|SEQUENCIAL
//   AMB [ms]                  le os 16 canais com tudo apagado (ambiente)
//   SCAN [n]                  n varreduras; uma linha por LED, enviada na hora
//   LED i                     acende so o LED i (com BRILHO e COR atuais)
//   OFF                       apaga tudo
//   PARAR                     interrompe uma varredura em andamento
//
// Respostas: $TIPO,campos*XX, onde XX e o XOR (hexadecimal) dos caracteres
// entre '$' e '*' (como nas sentencas NMEA dos GPS). Listas de 16 valores
// (fotodiodo 1 a 16) sao separadas por ';'. Valores em mV.
#include <Arduino.h>
#include <FastLED.h>
#include <WiFi.h>
#include <esp_system.h>
#include <math.h>

#define VERSAO "1.0"

// ---- Hardware ----
const uint8_t N_FD = 16;
// GPIO de cada fotodiodo (indice 0 = fotodiodo 1)
const uint8_t GPIO_DO_FD[N_FD] = {7, 6, 5, 4, 2, 1, 15, 16, 17, 8, 13, 14, 12, 11, 10, 9};

const int DATA_PIN = 21;
const uint8_t N_LEDS = 16;
CRGB leds[N_LEDS];

// Corrente estimada maxima permitida na fita (5 V da placa). A fita inteira
// no brilho 255 (~1 A) ja derrubou a placa.
const int LIMITE_MA = 300;

// ---- Configuracao de coleta ----
struct Config {
  uint8_t brilho = 60;
  CRGB cor = CRGB(255, 255, 255);
  uint16_t janelaMs = 20;   // tempo de media de cada estado (aceso/escuro)
  uint16_t esperaMs = 30;   // espera apos mudar o LED, antes de medir
  bool escuroPorLed = true; // false: um escuro por varredura
  bool rodizio = true;      // false: um canal por vez (para comparacao)
  uint16_t mascaraLeds = 0xFFFF;  // bit i = LED i+1 participa
} cfg;

uint32_t seq = 0;  // numero de sequencia das respostas

// ---- Saida com soma de verificacao ----
char linha[1024];

void enviar(const char *corpo) {
  uint8_t cs = 0;
  for (const char *p = corpo; *p; p++) cs ^= (uint8_t)*p;
  Serial.printf("$%s*%02X\n", corpo, cs);
}

// Acrescenta uma lista de 16 valores "v1;v2;...;v16" em linha[pos]
int anexarLista(int pos, const char *chave, const float *v, int casas) {
  pos += snprintf(linha + pos, sizeof(linha) - pos, ",%s=", chave);
  for (int f = 0; f < N_FD; f++) {
    pos += snprintf(linha + pos, sizeof(linha) - pos, f ? ";%.*f" : "%.*f", casas, v[f]);
  }
  return pos;
}

void erro(const char *msg) {
  snprintf(linha, sizeof(linha), "ERR,seq=%lu,%s", (unsigned long)++seq, msg);
  enviar(linha);
}

// ---- LEDs ----
int correnteEstimadaMa() {
  uint32_t soma = 0;
  for (int i = 0; i < N_LEDS; i++) soma += leds[i].r + leds[i].g + leds[i].b;
  // ~20 mA por cor em 255, escalado pelo brilho global; ~1 mA por LED em repouso
  return N_LEDS + (int)(soma * 20UL / 255 * cfg.brilho / 255);
}

void apagar() {
  fill_solid(leds, N_LEDS, CRGB::Black);
  FastLED.show();
}

// Acende so o LED idx (0..15). Devolve false se passar do limite de corrente.
bool acenderSo(int idx) {
  fill_solid(leds, N_LEDS, CRGB::Black);
  leds[idx] = cfg.cor;
  if (correnteEstimadaMa() > LIMITE_MA) {
    apagar();
    return false;
  }
  FastLED.setBrightness(cfg.brilho);
  FastLED.show();
  return true;
}

// ---- Leitura dos fotodiodos ----
// Media e desvio padrao de cada canal durante 'ms' milissegundos. A janela
// cobre varios periodos da PWM interna da WS2812B (~1 kHz), eliminando a
// oscilacao entre leituras isoladas.
//   rodizio: os 16 canais sao lidos alternadamente dentro da mesma janela
//            (todos medidos no mesmo intervalo; tempo total = ms)
//   sequencial: cada canal ocupa a janela inteira, um depois do outro
//            (tempo total = 16 x ms)
void medir(uint32_t ms, float media[N_FD], float desvio[N_FD], uint32_t &amostras) {
  double soma[N_FD] = {0}, soma2[N_FD] = {0};
  uint32_t n[N_FD] = {0};
  if (cfg.rodizio) {
    uint32_t t0 = millis();
    while (millis() - t0 < ms) {
      for (int f = 0; f < N_FD; f++) {
        float v = analogReadMilliVolts(GPIO_DO_FD[f]);
        soma[f] += v;
        soma2[f] += (double)v * v;
        n[f]++;
      }
    }
  } else {
    for (int f = 0; f < N_FD; f++) {
      uint32_t t0 = millis();
      while (millis() - t0 < ms) {
        float v = analogReadMilliVolts(GPIO_DO_FD[f]);
        soma[f] += v;
        soma2[f] += (double)v * v;
        n[f]++;
      }
    }
  }
  amostras = n[0];
  for (int f = 0; f < N_FD; f++) {
    double m = soma[f] / n[f];
    double var = soma2[f] / n[f] - m * m;
    media[f] = m;
    desvio[f] = var > 0 ? sqrt(var) : 0;
  }
}

// ---- Interrupcao de varredura ----
String entrada;

// Le o que chegou pela serial sem bloquear; devolve true se chegou PARAR.
bool pedidoParar() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      String cmd = entrada;
      entrada = "";
      cmd.trim();
      cmd.toUpperCase();
      if (cmd == "PARAR") return true;
      if (cmd.length()) erro("ocupado: varredura em andamento (envie PARAR)");
    } else {
      entrada += c;
    }
  }
  return false;
}

// ---- Comandos ----
void cmdInfo() {
  int pos = snprintf(linha, sizeof(linha), "INFO,seq=%lu,versao=%s,gpio=",
                     (unsigned long)++seq, VERSAO);
  for (int f = 0; f < N_FD; f++)
    pos += snprintf(linha + pos, sizeof(linha) - pos, f ? ";%u" : "%u", GPIO_DO_FD[f]);
  snprintf(linha + pos, sizeof(linha) - pos, ",n_leds=%u,limite_ma=%d,reset=%d",
           N_LEDS, LIMITE_MA, (int)esp_reset_reason());
  enviar(linha);
}

void textoMascara(char *dst, size_t tam) {
  int pos = 0;
  dst[0] = 0;
  for (int i = 0; i < N_LEDS; i++) {
    if (!(cfg.mascaraLeds & (1u << i))) continue;
    int j = i;
    while (j + 1 < N_LEDS && (cfg.mascaraLeds & (1u << (j + 1)))) j++;
    pos += snprintf(dst + pos, tam - pos, "%s%d", pos ? ";" : "", i + 1);
    if (j > i) pos += snprintf(dst + pos, tam - pos, "-%d", j + 1);
    i = j;
  }
}

void mostrarCfg() {
  char m[64];
  textoMascara(m, sizeof(m));
  snprintf(linha, sizeof(linha),
           "CFG,seq=%lu,brilho=%u,cor=%u;%u;%u,janela=%u,espera=%u,escuro=%s,leitura=%s,leds=%s",
           (unsigned long)++seq, cfg.brilho, cfg.cor.r, cfg.cor.g, cfg.cor.b, cfg.janelaMs,
           cfg.esperaMs, cfg.escuroPorLed ? "LED" : "VARREDURA",
           cfg.rodizio ? "RODIZIO" : "SEQUENCIAL", m);
  enviar(linha);
}

// "1-16", "1,3,5-8" -> mascara de bits; 0 se invalida
uint16_t lerMascara(String s) {
  uint16_t m = 0;
  s.replace(';', ',');
  while (s.length()) {
    int virg = s.indexOf(',');
    String item = virg < 0 ? s : s.substring(0, virg);
    s = virg < 0 ? "" : s.substring(virg + 1);
    int traco = item.indexOf('-');
    int a = item.toInt();
    int b = traco < 0 ? a : item.substring(traco + 1).toInt();
    if (a < 1 || b > N_LEDS || a > b) return 0;
    for (int i = a; i <= b; i++) m |= 1u << (i - 1);
  }
  return m;
}

void cmdCfg(String args) {
  Config novo = cfg;
  args.trim();
  while (args.length()) {
    int esp = args.indexOf(' ');
    String par = esp < 0 ? args : args.substring(0, esp);
    args = esp < 0 ? "" : args.substring(esp + 1);
    args.trim();
    int ig = par.indexOf('=');
    if (ig < 0) { erro(("parametro sem '=': " + par).c_str()); return; }
    String k = par.substring(0, ig), v = par.substring(ig + 1);
    if (k == "BRILHO") {
      int b = v.toInt();
      if (b < 0 || b > 255) { erro("BRILHO deve ser 0..255"); return; }
      novo.brilho = b;
    } else if (k == "COR") {
      int r, g, bl;
      v.replace(';', ',');
      if (sscanf(v.c_str(), "%d,%d,%d", &r, &g, &bl) != 3 || r < 0 || g < 0 || bl < 0 ||
          r > 255 || g > 255 || bl > 255) {
        erro("COR deve ser r,g,b (0..255)");
        return;
      }
      novo.cor = CRGB(r, g, bl);
    } else if (k == "JANELA") {
      int j = v.toInt();
      if (j < 1 || j > 2000) { erro("JANELA deve ser 1..2000 ms"); return; }
      novo.janelaMs = j;
    } else if (k == "ESPERA") {
      int e = v.toInt();
      if (e < 0 || e > 5000) { erro("ESPERA deve ser 0..5000 ms"); return; }
      novo.esperaMs = e;
    } else if (k == "ESCURO") {
      if (v == "LED") novo.escuroPorLed = true;
      else if (v == "VARREDURA") novo.escuroPorLed = false;
      else { erro("ESCURO deve ser LED ou VARREDURA"); return; }
    } else if (k == "LEITURA") {
      if (v == "RODIZIO") novo.rodizio = true;
      else if (v == "SEQUENCIAL") novo.rodizio = false;
      else { erro("LEITURA deve ser RODIZIO ou SEQUENCIAL"); return; }
    } else if (k == "LEDS") {
      uint16_t m = lerMascara(v);
      if (!m) { erro("LEDS invalido (ex.: 1-16 ou 1,3,5-8)"); return; }
      novo.mascaraLeds = m;
    } else {
      erro(("parametro desconhecido: " + k).c_str());
      return;
    }
  }
  // Um LED com a cor e o brilho novos precisa caber no limite de corrente
  uint32_t somaCor = novo.cor.r + novo.cor.g + novo.cor.b;
  if (N_LEDS + (int)(somaCor * 20UL / 255 * novo.brilho / 255) > LIMITE_MA) {
    erro("cor e brilho acima do limite de corrente");
    return;
  }
  cfg = novo;
  mostrarCfg();
}

void cmdAmb(String args) {
  int ms = args.length() ? args.toInt() : 200;
  if (ms < 1 || ms > 5000) { erro("AMB: janela deve ser 1..5000 ms"); return; }
  apagar();
  delay(cfg.esperaMs);
  float m[N_FD], d[N_FD];
  uint32_t n;
  medir(ms, m, d, n);
  int pos = snprintf(linha, sizeof(linha), "AMB,seq=%lu,janela=%d,n=%lu",
                     (unsigned long)++seq, ms, (unsigned long)n);
  pos = anexarLista(pos, "m", m, 1);
  anexarLista(pos, "d", d, 1);
  enviar(linha);
}

void cmdScan(String args) {
  int nVarr = args.length() ? args.toInt() : 1;
  if (nVarr < 1 || nVarr > 100) { erro("SCAN: n deve ser 1..100"); return; }
  const uint32_t s = ++seq;
  char m[64];
  textoMascara(m, sizeof(m));
  snprintf(linha, sizeof(linha),
           "INI,seq=%lu,varreduras=%d,brilho=%u,cor=%u;%u;%u,janela=%u,espera=%u,escuro=%s,leitura=%s,leds=%s",
           (unsigned long)s, nVarr, cfg.brilho, cfg.cor.r, cfg.cor.g, cfg.cor.b, cfg.janelaMs,
           cfg.esperaMs, cfg.escuroPorLed ? "LED" : "VARREDURA",
           cfg.rodizio ? "RODIZIO" : "SEQUENCIAL", m);
  enviar(linha);

  const uint32_t t0 = millis();
  bool abortado = false;
  float ac[N_FD], dac[N_FD], es[N_FD], des[N_FD];
  uint32_t nA = 0, nE = 0;
  for (int v = 1; v <= nVarr && !abortado; v++) {
    if (!cfg.escuroPorLed) {  // um escuro para a varredura inteira
      apagar();
      delay(cfg.esperaMs);
      medir(cfg.janelaMs, es, des, nE);
    }
    for (int i = 0; i < N_LEDS; i++) {
      if (!(cfg.mascaraLeds & (1u << i))) continue;
      if (pedidoParar()) { abortado = true; break; }
      if (cfg.escuroPorLed) {
        apagar();
        delay(cfg.esperaMs);
        medir(cfg.janelaMs, es, des, nE);
      }
      if (!acenderSo(i)) { erro("limite de corrente"); abortado = true; break; }
      delay(cfg.esperaMs);
      medir(cfg.janelaMs, ac, dac, nA);
      int pos = snprintf(linha, sizeof(linha), "L,seq=%lu,v=%d,led=%d,t=%lu,n=%lu",
                         (unsigned long)s, v, i + 1, (unsigned long)(millis() - t0),
                         (unsigned long)nA);
      pos = anexarLista(pos, "a", ac, 1);
      pos = anexarLista(pos, "e", es, 1);
      pos = anexarLista(pos, "da", dac, 1);
      anexarLista(pos, "de", des, 1);
      enviar(linha);
    }
  }
  apagar();
  snprintf(linha, sizeof(linha), "FIM,seq=%lu,tempo_ms=%lu,abortado=%d", (unsigned long)s,
           (unsigned long)(millis() - t0), abortado ? 1 : 0);
  enviar(linha);
}

void cmdLed(String args) {
  int i = args.toInt();
  if (i < 1 || i > N_LEDS) { erro("LED deve ser 1..16"); return; }
  if (!acenderSo(i - 1)) { erro("limite de corrente"); return; }
  snprintf(linha, sizeof(linha), "OK,seq=%lu,LED=%d", (unsigned long)++seq, i);
  enviar(linha);
}

void processar(String cmd) {
  cmd.trim();
  if (!cmd.length()) return;
  cmd.toUpperCase();
  int esp = cmd.indexOf(' ');
  String nome = esp < 0 ? cmd : cmd.substring(0, esp);
  String args = esp < 0 ? "" : cmd.substring(esp + 1);
  args.trim();

  if (nome == "INFO") cmdInfo();
  else if (nome == "CFG") { if (args.length()) cmdCfg(args); else mostrarCfg(); }
  else if (nome == "AMB") cmdAmb(args);
  else if (nome == "SCAN") cmdScan(args);
  else if (nome == "LED") cmdLed(args);
  else if (nome == "OFF") {
    apagar();
    snprintf(linha, sizeof(linha), "OK,seq=%lu,OFF", (unsigned long)++seq);
    enviar(linha);
  } else if (nome == "PARAR") {
    snprintf(linha, sizeof(linha), "OK,seq=%lu,PARAR,nada_em_andamento", (unsigned long)++seq);
    enviar(linha);
  } else {
    erro(("comando desconhecido: " + nome).c_str());
  }
}

void setup() {
  Serial.begin(115200);
  // Desliga Wi-Fi e Bluetooth: o ADC2 (GPIO 11 a 17) e compartilhado com o Wi-Fi
  WiFi.mode(WIFI_OFF);
  btStop();

  FastLED.addLeds<WS2812B, DATA_PIN, GRB>(leds, N_LEDS);
  FastLED.setDither(0);  // brilho baixo exato e estavel
  apagar();

  analogReadResolution(12);
  analogSetAttenuation(ADC_11db);  // faixa ~0-3,1 V; saida do LM324 vai a ~1,9 V
  for (int f = 0; f < N_FD; f++) analogRead(GPIO_DO_FD[f]);  // registra os pinos no ADC

  for (uint32_t t0 = millis(); !Serial && millis() - t0 < 2000;) delay(10);
  snprintf(linha, sizeof(linha), "BOOT,versao=%s,reset=%d", VERSAO, (int)esp_reset_reason());
  enviar(linha);
}

void loop() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      String cmd = entrada;
      entrada = "";
      processar(cmd);
    } else if (entrada.length() < 200) {
      entrada += c;
    }
  }
}
