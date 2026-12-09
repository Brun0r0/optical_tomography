# Educational Optical Tomograph

A low-cost optical computed tomograph built for teaching. A ring of 16 LEDs and 16 photodiodes scans a cross-section of an object with visible light. A desktop program reconstructs the image and estimates the object's shape, size and position.

*Versão em português: [LEIA-ME.md](LEIA-ME.md)*

<p align="center"><img src="docs/imagens/prototipo.png" alt="Assembled prototype" width="320"></p>

The project started as my undergraduate thesis in Computer Engineering at UTFPR (Campus Toledo, 2026). The thesis aimed at a working, reproducible instrument with a simple reconstruction method, linear back-projection. This repository goes beyond that scope and explores other reconstruction methods on the same hardware and simulator.

> The figures come from the thesis, so their labels are in Portuguese.

## How it works

1. 16 addressable LEDs (WS2812B) alternate with 16 photodiodes (BPW34) around a 75 mm ring.
2. The firmware turns on one LED at a time and reads all 16 photodiodes. A full scan gives 16 × 16 light rays in a fan-beam geometry.
3. Each reading is compared with a calibration taken with the ring empty. The result is the transmission `T` of every ray: 1 means the light passed, 0 means it was blocked.
4. The rays form a sinogram (LED × position in the fan). A reconstruction method turns the sinogram into an image of the cross-section on a pixel grid.
5. Shape models (circle, ellipse, rectangle and triangle) are fitted to the measured transmission and compared by BIC. The result is one sentence, such as *"round object of ~41 mm, at the center"*.

<p align="center"><img src="docs/imagens/reconstrucao.png" alt="Ring, rays of one LED, back-projection of one LED and of all 16 LEDs"></p>

## Hardware

| Part | Details |
|---|---|
| Microcontroller | ESP32-S3 |
| Light sources | 16 WS2812B LEDs on one data line (GPIO 21) |
| Detectors | 16 BPW34 photodiodes, each with an LM324 transimpedance amplifier at 3.3 V, read by the ESP32-S3 ADC |
| Structure | 3D-printed ring (75 mm inner diameter) and case |
| Material cost | about R$ 354 (the bill of materials is in the thesis) |

## Software

**Firmware** (`firmware/`, PlatformIO with Arduino and FastLED)
- Text protocol at 115200 baud, with the commands `INFO`, `CFG KEY=VALUE ...`, `AMB`, `SCAN [n]`, `LED i`, `OFF` and `PARAR`.
- Replies have the form `$TYPE,fields*XX`, with an XOR checksum, as in GPS NMEA sentences.
- A full scan takes about 0.92 s with the default settings.
- The protocol is documented in the header of `firmware/src/main.cpp`.

**Processing core** (`app/nucleo/`, numpy and scipy only, no GUI)
- Shared by the interface, the tests and the command-line tools.

**Desktop program** (`app/tomografo.py`, PySide6 and pyqtgraph)
- Three data sources: the board, a simulator, or saved files.
- A clickable ring, to select an LED or exclude a photodiode.
- A live sinogram, LED-by-LED back-projection, the fitted shape and a comparison of LED colors.

<p align="center"><img src="docs/imagens/interface.png" alt="Main window: ring with rays, reconstructed image with fitted circle, settings and sinogram"></p>

| Path | Contents |
|---|---|
| `firmware/src/main.cpp` | Acquisition firmware: LED strip, reading of the 16 channels, scans and protocol |
| `firmware/platformio.ini` | PlatformIO environments (`aquisicao` is the main one) |
| `firmware/diag/`, `firmware/tools/` | Channel diagnostics and serial helper scripts |
| `app/tomografo.py`, `app/gui/` | Graphical program: windows, plots and data sources |
| `app/nucleo/anel.py` | Ring geometry, rays and the system matrix `A` (length of each ray in each pixel) |
| `app/nucleo/calibracao.py` | Empty-ring calibration, mask of valid rays and transmission |
| `app/nucleo/reconstrucao.py` | Sinogram and reconstruction methods |
| `app/nucleo/formas.py` | Shape fitting, BIC model selection and the result sentence |
| `app/nucleo/simulador.py` | Scan simulator with virtual objects and the real board's channel defects |
| `app/nucleo/serial_io.py`, `app/nucleo/dados.py` | Serial communication and recording of measurements (JSON) |
| `app/testes/` | Automated tests of the core (no board needed) |
| `app/coletar.py` | Data collection from the command line |
| `dados/` | Measurements recorded in the experiments |

## Reconstruction methods

All methods in `app/nucleo/reconstrucao.py` take the same arguments, `method(grade, T, validos)`:
- `grade = anel.grade(n)` is an n × n pixel grid with its system matrix;
- `T` is the 16 × 16 transmission;
- `validos` is the mask of usable rays.

| Function | Method | Output |
|---|---|---|
| `lbp` | **Linear back-projection**, the method used in the thesis. Each ray spreads its shadow `1 − T` over the pixels it crosses, normalized by coverage. | Shadow image, from 0 to 1 |
| `sart` | **Simultaneous Algebraic Reconstruction Technique** on `p = −ln T`. It uses relaxation and a non-negativity constraint, and a callback after each iteration lets the interface show the image forming. | Attenuation coefficient (mm⁻¹) |
| `escultura` | **Visual hull ("carving").** A free ray (high `T`) proves that every pixel it crosses is empty. Pixels crossed only by blocked rays are kept as occupied. | Binary silhouette |

Post-processing:
- in `reconstrucao.py`, `limiarizar` thresholds the image and `contar_objetos` counts the objects;
- `formas.ajustar` fits the shape models directly to `T`, without going through the image, and weights each ray by its uncertainty.

## Results from the thesis

**Simulation, with the real board's characteristics**
- The shape was recognized in **94 %** of 72 test objects.
- All errors happened with objects at the center of the ring.
- The smallest circle detected at the center was **6 mm**.

**Real objects**
- A glass spray bottle of 40 mm was estimated at **~41 mm**, round, at the center.

**Limitations**
- Pixels are about 2.3 mm and the light beams about 3 mm wide, so a plate 1 mm thick was estimated at about 8 mm.
- Shadows cannot reveal concavities.
- Few rays cross the center of the ring.
- Reflection and refraction are not modeled.

<p align="center">
<img src="docs/imagens/resultado_borrifador.png" alt="Glass spray bottle: rays and reconstruction" width="48%">
<img src="docs/imagens/simulador.png" alt="Simulator examples: circle, square and rectangle" width="48%">
</p>

The calibration measures every ray twice: with its LED on and with the LEDs off. Rays that a photodiode cannot see ("blind" rays) are masked out. The figure shows a simplified example with 4 LEDs.

<p align="center"><img src="docs/imagens/calibracao.png" alt="Calibration: LED on, LEDs off, reference of each ray" width="80%"></p>

## Roadmap: beyond the thesis

The thesis used only linear back-projection. The next steps look for better reconstruction from the same data, and the simulator lets each method be compared on objects of known shape.

- [ ] **Benchmark.** A common script that runs every method on the same simulated and recorded scans. It reports IoU with the true silhouette, size error, position error and run time, so methods are compared by numbers and not by how the images look.
- [ ] **Filtered back-projection (FBP) for fan beams.** The classical baseline of CT, with the ramp filter adapted to the ring's fan geometry. With 16 × 16 rays the angular sampling is very sparse, so the choice of window (Shepp–Logan, Hann) matters.
- [ ] **ART and SIRT.** Compare row-by-row (Kaczmarz) and simultaneous updates with the current SART, in convergence speed and noise.
- [ ] **Regularized least squares.** Tikhonov and total variation (TV) regularization. With at most 256 rays, fewer after masking, and about 800 pixels inside the ring on the default 32 × 32 grid, the problem is heavily under-determined and needs prior knowledge.
- [ ] **Constrained and sparse methods.** Non-negative least squares (`scipy.optimize.nnls`), box constraints (0 ≤ μ ≤ μ_max) and compressed sensing for piecewise-constant objects.
- [ ] **Binary and shape-based tomography.** Reconstruct directly as occupied or empty pixels, or as a parametric shape, extending the current shape fitting.
- [ ] **Better forward model.** Include beam width, the angular response of LEDs and photodiodes, refraction and scattering, toward diffuse optical tomography (DOT) of translucent objects.
- [ ] **Learning-based reconstruction.** Train a small network on simulator data, either from sinogram to image or as post-processing of `lbp` or `sart`, and test it on real scans.
- [ ] **Uncertainty.** Carry the per-ray uncertainty already estimated by `calibracao.incerteza` into the image and the shape estimate.
- [ ] **Web Serial interface.** Control the board and view the reconstruction in the browser, with nothing to install.

## Getting started

You need Python 3.12, and [PlatformIO](https://platformio.org/) for the firmware.

```bash
py -3.12 -m venv .venv                         # Windows; use python3 on other systems
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Run the program. It starts with the simulator, so no hardware is needed:

```bash
.venv\Scripts\python.exe app\tomografo.py
.venv\Scripts\python.exe app\tomografo.py --fonte Placa     # with the board connected
```

A typical session:
1. With the ring empty, click *Calibrar (anel vazio)*.
2. Place the object and click *Iniciar tomografia*.
3. Read the result below the image. The details are in the *Registro* tab.

Build and flash the firmware:

```bash
pio run -d firmware -e aquisicao              # build
pio run -d firmware -e aquisicao -t upload    # build and flash
```

Collect data from the command line. The measurements are saved in `dados/sessoes/`:

```bash
.venv\Scripts\python.exe app\coletar.py --objeto vazio --n 3
```

Run the tests:

```bash
.venv\Scripts\python.exe -m unittest discover -s app\testes -v
```

## Known issues and cautions

- **Do not light the whole strip at brightness 255.** It draws about 1 A from the board's 5 V and has already reset the ESP32. The firmware limits the estimated current.
- **Open the serial port with DTR and RTS off.** Otherwise the ESP32-S3 resets.
- **This board has some faulty channels**, found in the diagnosis of 2026-12-05. The calibration mask excludes them automatically, and the simulator reproduces them.
  - GPIO 1 repeats GPIO 2.
  - GPIO 15 repeats photodiode 1.
  - Photodiodes 2, 3 and 15 respond weakly or not at all.
  - Photodiode 10 (GPIO 8) is unstable.

## Citation

If you use this project, please cite the thesis:

> BRUNORO, Gabriel Castaman. **Desenvolvimento de um Tomógrafo Computadorizado Óptico para Fins Educacionais** (*Development of an Optical Computed Tomograph for Educational Purposes*). Undergraduate thesis (Computer Engineering), Universidade Tecnológica Federal do Paraná, Toledo, 2026. Advisor: Prof. Dr. Tiago Piovesan Vendruscolo.

## License

[MIT](LICENSE)
