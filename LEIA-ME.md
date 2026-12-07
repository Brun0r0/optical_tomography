# Código do tomógrafo óptico

Esta pasta guarda tudo o que é código e dado experimental. O texto do TCC (LaTeX/Overleaf) fica em `..\TCC 2 - Gabriel_Brunoro` e não deve receber arquivos daqui.

| Pasta | Conteúdo |
|---|---|
| `firmware\` | Projeto PlatformIO do ESP32-S3 (fita de LEDs WS2812B no GPIO 21, 16 fotodíodos BPW34 com LM324). |
| `firmware\diag\` | Firmwares de diagnóstico. `teste_pinos.cpp` é o principal (comando `q N` = mapa LED × fotodíodo no brilho N). |
| `firmware\tools\` | `serial_cmd.py` (envia comandos pela serial sem resetar a placa) e `monitor.py` (monitor de estabilidade). |
| `firmware\Images\` | Fotos mapeadas da placa e da sequência LED/fotodíodo. |
| `firmware\logs\` | Registros do monitor de estabilidade. |
| `app\nucleo\` | Núcleo em Python (só numpy/scipy, sem interface): `serial_io.py` (protocolo com a placa), `dados.py` (varreduras e JSON), `anel.py` (geometria, raios e matriz do sistema), `calibracao.py` (calibração com o anel vazio, máscara de raios e transmissão), `simulador.py` (varreduras sintéticas com os defeitos reais da placa, cores e filtros coloridos), `reconstrucao.py` (sinograma e LBP; também SART e escultura por raios livres, disponíveis no núcleo e fora da interface) e `formas.py` (ajuste de formas, frase do resultado e descritores da silhueta). |
| `app\testes\` | Testes automáticos do núcleo (não precisam da placa). |
| `app\tomografo.py` e `app\gui\` | Programa com interface (PySide6 + pyqtgraph): fontes Simulador, Placa e Arquivo; anel clicável; sinograma ao vivo; LBP (com retroprojeção LED a LED); forma ajustada e resultado em uma frase; comparação de cores; máscara e calibração. |
| `app\coletar.py` | Coleta pela linha de comando: ambiente + varreduras, gravadas em `dados\sessoes\`. |
| `app\` (demais) | Rascunho antigo da interface (`interface.py`, `logica.py`, `main.py`), a ser substituído. |
| `dados\diagnostico_2026-12-05\` | Resultados dos testes de diagnóstico dos canais (mapas, rampas, testes antes e depois das soldas). |
| `dados\validacao_firmware\` | Validação do firmware de aquisição (06/12/2026): rodízio × sequencial, janelas, espera, modo do escuro. |
| `docs\` | Notas do projeto, lista de componentes e esquemático do circuito do fotodíodo. |

## Compilar e gravar o firmware

```
pio run -d firmware -e aquisicao              # só compilar
pio run -d firmware -e aquisicao -t upload    # compilar e gravar
```

Ambientes em `firmware\platformio.ini`: `aquisicao` (padrão, `src\main.cpp`: firmware do tomógrafo), `teste_pinos` (diagnóstico), `led_test` (fita de LEDs), `diag` e `canais` (testes antigos).

## Ambiente Python

```
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Protocolo do firmware de aquisição

Comandos em texto, um por linha (115200): `INFO`, `CFG CHAVE=VALOR ...` (BRILHO, COR=r,g,b, JANELA, ESPERA, ESCURO=LED|VARREDURA, LEDS=1-16, LEITURA=RODIZIO|SEQUENCIAL), `AMB [ms]`, `SCAN [n]`, `LED i`, `OFF`, `PARAR`. Respostas no formato `$TIPO,campos*XX`, com soma de verificação XOR (como nas sentenças NMEA). Detalhes no cabeçalho de `firmware\src\main.cpp`.

```
.venv\Scripts\python.exe app\coletar.py --objeto vazio --n 3
```

Na validação de 06/12/2026, a combinação padrão (brilho 60, janela 20 ms, espera 30 ms, escuro por varredura, leitura em rodízio) levou cerca de 0,9 s por varredura.

## Programa com interface

```
.venv\Scripts\python.exe app\tomografo.py                 # começa no simulador
.venv\Scripts\python.exe app\tomografo.py --fonte Placa
```

Roteiro: clique em "Calibrar (anel vazio)" (8 varreduras por padrão), coloque o objeto e clique em "Iniciar tomografia". O resultado aparece numa frase (forma, tamanho e posição); os detalhes ficam na aba Registro. O sinograma da aba Coleta se preenche enquanto os LEDs acendem, e "Retroprojeção LED a LED" mostra a imagem se formando a partir dele. Cada cor de LED tem sua calibração: ao trocar a cor, calibre de novo. A aba Cores repete calibração e tomografia em várias cores (prontas ou escolhidas no seletor) e compara o sinal e a luz que atravessa o objeto. No anel, clicar num LED mostra só os raios dele (na placa, acende o LED); clicar num fotodíodo o exclui da reconstrução. Medidas da placa são gravadas em `dados\sessoes\`; "Abrir medidas…" revê sessões antigas (as de anel "vazio" viram calibração).

## Testes do núcleo

```
.venv\Scripts\python.exe -m unittest discover -s app\testes -v
```

Os testes usam a calibração real de `dados\validacao_firmware` no simulador, para que os canais com defeito da placa entrem na conta.

## Enviar comandos à placa (firmware de diagnóstico)

```
python firmware\tools\serial_cmd.py COM7 "q 60" "sleep 45"
```

A porta serial deve ser aberta com DTR e RTS desligados; caso contrário, o ESP32-S3 reinicia.

## Cuidados

- Não acender a fita inteira no brilho 255: a corrente (cerca de 1 A nos 5 V da placa) já reiniciou o ESP32.
- Canais com problema conhecido (teste de 05/12/2026): o GPIO 1 repete o GPIO 2; o GPIO 15 repete o padrão do fotodíodo 1; os fotodíodos 2, 3 e 15 respondem pouco ou nada; o fotodíodo 10 (GPIO 8) é instável.
