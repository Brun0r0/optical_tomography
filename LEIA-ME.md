# Tomógrafo óptico educacional

Este é um tomógrafo computadorizado óptico de baixo custo, feito para o ensino. Um anel com 16 LEDs e 16 fotodiodos varre um corte do objeto com luz visível, e um programa no computador reconstrói a imagem e estima a forma, o tamanho e a posição do objeto.

*English version: [README.md](README.md)*

<p align="center"><img src="docs/imagens/prototipo.png" alt="Protótipo montado" width="320"></p>

O projeto começou como meu Trabalho de Conclusão de Curso em Engenharia de Computação na UTFPR (Campus Toledo, 2026). O TCC buscou um instrumento funcional e reproduzível, com um método de reconstrução simples, a retroprojeção linear. Este repositório vai além desse escopo e explora outros métodos de reconstrução com o mesmo hardware e o mesmo simulador.

## Funcionamento

1. Os 16 LEDs endereçáveis (WS2812B) ficam intercalados com os 16 fotodiodos (BPW34) num anel de 75 mm.
2. O *firmware* acende um LED por vez e lê os 16 fotodiodos. Uma varredura completa gera 16 × 16 raios de luz, em geometria de leque.
3. Cada leitura é comparada com a calibração feita com o anel vazio. O resultado é a transmissão `T` de cada raio: 1 quando a luz passou e 0 quando foi bloqueada.
4. Os raios formam o sinograma (LED × posição no leque). A partir dele, um método de reconstrução gera a imagem do corte numa grade de *pixels*.
5. Modelos de forma (círculo, elipse, retângulo e triângulo) são ajustados à transmissão medida e comparados pelo critério BIC. O resultado sai em uma frase, como *"Objeto redondo de ~41 mm, no centro"*.

<p align="center"><img src="docs/imagens/reconstrucao.png" alt="Anel, raios de um LED, retroprojeção de um LED e dos 16 LEDs"></p>

## Hardware

| Parte | Detalhes |
|---|---|
| Microcontrolador | ESP32-S3 |
| Fontes de luz | 16 LEDs WS2812B numa única linha de dados (GPIO 21) |
| Detectores | 16 fotodiodos BPW34, cada um com amplificador de transimpedância (LM324) em 3,3 V, lidos pelo ADC do ESP32-S3 |
| Estrutura | Anel (75 mm de diâmetro interno) e caixa impressos em 3D |
| Custo dos materiais | cerca de R$ 354 (lista completa no TCC) |

## Software

**Firmware** (`firmware/`, PlatformIO com Arduino e FastLED)
- Protocolo em texto a 115200 baud, com os comandos `INFO`, `CFG CHAVE=VALOR ...`, `AMB`, `SCAN [n]`, `LED i`, `OFF` e `PARAR`.
- As respostas têm o formato `$TIPO,campos*XX`, com soma de verificação XOR, como nas sentenças NMEA dos GPS.
- Uma varredura completa leva cerca de 0,92 s na configuração padrão.
- Os parâmetros do `CFG` são `BRILHO`, `COR=r,g,b`, `JANELA`, `ESPERA`, `ESCURO=LED|VARREDURA`, `LEDS=1-16` e `LEITURA=RODIZIO|SEQUENCIAL`. Os detalhes estão no cabeçalho de `firmware/src/main.cpp`.

**Núcleo de processamento** (`app/nucleo/`, só numpy e scipy, sem interface)
- Usado pela interface, pelos testes e pelas ferramentas de linha de comando.

**Programa com interface** (`app/tomografo.py`, PySide6 e pyqtgraph)
- Três fontes de dados: a placa, o simulador ou arquivos gravados.
- Anel clicável: um clique num LED mostra só os raios dele (na placa, acende o LED); um clique num fotodiodo o exclui da reconstrução.
- Sinograma ao vivo, retroprojeção LED a LED, forma ajustada e comparação entre cores de LED.

<p align="center"><img src="docs/imagens/interface.png" alt="Janela principal: anel com raios, imagem reconstruída com o círculo ajustado, configurações e sinograma"></p>

| Arquivo ou pasta | Conteúdo |
|---|---|
| `firmware/src/main.cpp` | *Firmware* de aquisição: fita de LEDs, leitura dos 16 canais, varreduras e protocolo |
| `firmware/platformio.ini` | Ambientes do PlatformIO: `aquisicao` (principal), `teste_pinos`, `led_test`, `diag` e `canais` |
| `firmware/diag/`, `firmware/tools/` | Diagnóstico dos canais e scripts de apoio pela serial |
| `app/tomografo.py`, `app/gui/` | Programa com interface: janelas, gráficos e fontes de dados |
| `app/nucleo/anel.py` | Geometria do anel, raios e matriz do sistema `A` (comprimento de cada raio em cada *pixel*) |
| `app/nucleo/calibracao.py` | Calibração com o anel vazio, máscara de raios válidos e transmissão |
| `app/nucleo/reconstrucao.py` | Sinograma e métodos de reconstrução |
| `app/nucleo/formas.py` | Ajuste de formas, seleção de modelos pelo BIC e frase do resultado |
| `app/nucleo/simulador.py` | Simulador de varreduras com objetos virtuais e os defeitos reais dos canais da placa |
| `app/nucleo/serial_io.py`, `app/nucleo/dados.py` | Comunicação serial e gravação das medidas (JSON) |
| `app/testes/` | Testes automáticos do núcleo (não precisam da placa) |
| `app/coletar.py` | Coleta de medidas pela linha de comando |
| `dados/` | Medidas gravadas nos ensaios, nos diagnósticos e na validação do *firmware* |

## Métodos de reconstrução

Todos os métodos de `app/nucleo/reconstrucao.py` recebem os mesmos argumentos, `metodo(grade, T, validos)`:
- `grade = anel.grade(n)` é a grade de n × n *pixels* com a sua matriz do sistema;
- `T` é a transmissão 16 × 16;
- `validos` é a máscara de raios aproveitáveis.

| Função | Método | Saída |
|---|---|---|
| `lbp` | **Retroprojeção linear**, o método usado no TCC. Cada raio espalha a sua sombra `1 − T` pelos *pixels* que atravessa, e o resultado é normalizado pela cobertura. | Imagem de sombra, de 0 a 1 |
| `sart` | **Técnica algébrica de reconstrução simultânea (SART)** sobre `p = −ln T`. Usa relaxação e a restrição de valores não negativos, e uma função chamada a cada iteração permite à interface mostrar a imagem se formando. | Coeficiente de atenuação (mm⁻¹) |
| `escultura` | **Casco visual.** Um raio livre (`T` alto) prova que os *pixels* que ele atravessa estão vazios. Fica ocupado o que só raios bloqueados atravessam. | Silhueta binária |

Pós-processamento:
- em `reconstrucao.py`, `limiarizar` separa o objeto do fundo e `contar_objetos` conta os objetos;
- `formas.ajustar` ajusta os modelos de forma direto à transmissão, sem passar pela imagem, e dá a cada raio um peso de acordo com a sua incerteza.

## Resultados do TCC

**Simulação, com as características da placa real**
- A forma foi reconhecida em **94%** de 72 objetos de teste.
- Todos os erros ocorreram com objetos no centro do anel.
- O menor círculo detectado no centro foi o de **6 mm**.

**Objetos reais**
- O borrifador de vidro, de 40 mm, foi estimado em **~41 mm**, redondo e no centro.

**Limitações**
- Os *pixels* têm cerca de 2,3 mm e os feixes de luz cerca de 3 mm de largura; por isso, uma placa de 1 mm de espessura foi estimada com cerca de 8 mm.
- Sombras não revelam concavidades.
- Poucos raios atravessam o centro do anel.
- Reflexão e refração não entram no modelo.

<p align="center">
<img src="docs/imagens/resultado_borrifador.png" alt="Borrifador de vidro: raios e reconstrução" width="48%">
<img src="docs/imagens/simulador.png" alt="Exemplos do simulador: círculo, quadrado e retângulo" width="48%">
</p>

A calibração mede cada raio duas vezes: com o LED aceso e com os LEDs apagados. Os raios que o fotodiodo não enxerga ("cegos") ficam fora da máscara. A figura mostra um exemplo simplificado, com 4 LEDs.

<p align="center"><img src="docs/imagens/calibracao.png" alt="Calibração: LED aceso, LEDs apagados e referência de cada raio" width="80%"></p>

## Próximos passos: além do TCC

O TCC usou só a retroprojeção linear. Os próximos passos buscam reconstruções melhores a partir dos mesmos dados, e o simulador permite comparar cada método com objetos de forma conhecida.

- [ ] **Comparação padronizada.** Um script comum que roda todos os métodos sobre as mesmas varreduras, simuladas e gravadas. Ele mede a sobreposição com a silhueta real (IoU), os erros de tamanho e de posição e o tempo, para comparar os métodos por números e não pela aparência das imagens.
- [ ] **Retroprojeção filtrada (FBP) para feixes em leque.** É a referência clássica da tomografia, com o filtro rampa adaptado à geometria do anel. Com 16 × 16 raios a amostragem angular é muito esparsa, por isso a escolha da janela (Shepp–Logan, Hann) importa.
- [ ] **ART e SIRT.** Comparar a correção raio a raio (Kaczmarz) e a simultânea com o SART atual, em velocidade de convergência e ruído.
- [ ] **Mínimos quadrados regularizados.** Regularização de Tikhonov e por variação total (TV). Com no máximo 256 raios, menos depois da máscara, e cerca de 800 *pixels* dentro do anel na grade padrão de 32 × 32, o problema é muito subdeterminado e precisa de informação prévia.
- [ ] **Métodos com restrições e esparsidade.** Mínimos quadrados não negativos (`scipy.optimize.nnls`), limites de valores (0 ≤ μ ≤ μ_máx) e *compressed sensing* para objetos de atenuação uniforme.
- [ ] **Tomografia binária e por formas.** Reconstruir direto como *pixel* ocupado ou vazio, ou como uma forma paramétrica, ampliando o ajuste de formas atual.
- [ ] **Modelo direto mais completo.** Incluir a largura do feixe, a resposta angular dos LEDs e dos fotodiodos, a refração e o espalhamento, em direção à tomografia óptica difusa (DOT) de objetos translúcidos.
- [ ] **Reconstrução por aprendizado de máquina.** Treinar uma rede pequena com dados do simulador, do sinograma para a imagem ou como pós-processamento do `lbp` ou do `sart`, e testá-la com varreduras reais.
- [ ] **Incerteza.** Levar a incerteza de cada raio, já estimada em `calibracao.incerteza`, para a imagem e para a estimativa da forma.
- [ ] **Interface com Web Serial.** Controlar a placa e ver a reconstrução no navegador, sem instalar nada.

## Como usar

É preciso ter o Python 3.12 e, para o *firmware*, o [PlatformIO](https://platformio.org/).

```bash
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Para abrir o programa (ele começa no simulador, então não precisa da placa):

```bash
.venv\Scripts\python.exe app\tomografo.py
.venv\Scripts\python.exe app\tomografo.py --fonte Placa     # com a placa conectada
```

Roteiro:
1. Com o anel vazio, clique em *Calibrar (anel vazio)*. São 8 varreduras por padrão.
2. Coloque o objeto e clique em *Iniciar tomografia*.
3. Leia o resultado abaixo da imagem. Os detalhes ficam na aba *Registro*.

Outras funções do programa:
- **Calibração por cor:** cada cor de LED tem a sua calibração; ao trocar a cor, calibre de novo.
- **Aba Cores:** repete a calibração e a tomografia em várias cores e compara o sinal e a luz que atravessa o objeto.
- **Abrir medidas…:** revê sessões antigas; as sessões com anel "vazio" viram calibração.

Para compilar e gravar o *firmware*:

```bash
pio run -d firmware -e aquisicao              # só compilar
pio run -d firmware -e aquisicao -t upload    # compilar e gravar
```

Para coletar pela linha de comando (as medidas são gravadas em `dados/sessoes/`):

```bash
.venv\Scripts\python.exe app\coletar.py --objeto vazio --n 3
```

Para rodar os testes (eles usam a calibração real de `dados/validacao_firmware` no simulador, para que os canais com defeito da placa entrem na conta):

```bash
.venv\Scripts\python.exe -m unittest discover -s app\testes -v
```

Para enviar comandos ao *firmware* de diagnóstico:

```bash
python firmware\tools\serial_cmd.py COM7 "q 60" "sleep 45"
```

## Cuidados

- **Não acender a fita inteira no brilho 255.** A corrente, de cerca de 1 A nos 5 V da placa, já reiniciou o ESP32. O *firmware* limita a corrente estimada.
- **Abrir a porta serial com DTR e RTS desligados.** Caso contrário, o ESP32-S3 reinicia.
- **Canais com problema conhecido** (diagnóstico de 05/12/2026). A máscara da calibração os exclui automaticamente, e o simulador os reproduz.
  - O GPIO 1 repete o GPIO 2.
  - O GPIO 15 repete o padrão do fotodiodo 1.
  - Os fotodiodos 2, 3 e 15 respondem pouco ou nada.
  - O fotodiodo 10 (GPIO 8) é instável.

## Como citar

> BRUNORO, Gabriel Castaman. **Desenvolvimento de um Tomógrafo Computadorizado Óptico para Fins Educacionais**. Trabalho de Conclusão de Curso (Bacharelado em Engenharia de Computação) – Universidade Tecnológica Federal do Paraná, Toledo, 2026. Orientador: Prof. Dr. Tiago Piovesan Vendruscolo.

## Licença

[MIT](LICENSE)
