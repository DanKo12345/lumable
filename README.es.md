# LumaBLE

Aplicación de escritorio para Windows para controlar controladores BLE RGB de tiras LED.

LumaBLE escanea controladores Bluetooth compatibles cercanos, se conecta al dispositivo, cambia el
color RGB, el brillo y el encendido, aplica efectos integrados, ajusta la velocidad de los efectos y
guarda perfiles de iluminación reutilizables. También incluye sincronización con pantalla,
controles en la bandeja, horarios locales, diagnósticos, temas y activación Pro para funciones
avanzadas.

Autor: `dollza`

Versión: `0.5.0 beta`.

Descarga la última build para Windows desde la página de
[Releases](https://github.com/DanKo12345/lumable/releases/tag/v0.5.0-beta).

Si usas la versión 0.4.7 o anterior, instala la 0.5.0 manualmente una vez. Para la edición portátil, extrae el ZIP completo en una carpeta nueva, incluido `LumaBLE.portable`. A partir de la 0.5.0, las siguientes versiones firmadas se podrán descargar e instalar desde la aplicación.

Si encuentras un error o tu controlador no funciona, abre un
[Issue](https://github.com/DanKo12345/lumable/issues).

Otros idiomas:

- [English](README.md)
- [Русский](README.ru.md)
- [中文](README.zh.md)

![Nuevos controles de color y acceso a la tira en la barra lateral](docs/images/lumable-color-0.5.0.png)

*Interfaz de la versión 0.5.0 beta. Colores y conexión de demostración.*

[Comparar 0.4.7 y 0.5.0](docs/releases/0.5.0-before-after.md)

## Funciones principales

- Deslizadores RGB, selector HEX/HSV, brillo y control de encendido.
- Efectos BLE integrados con control de velocidad cuando el protocolo lo permite.
- Perfiles de iluminación reutilizables y modos rápidos.
- Modo Pantalla + música: la pantalla define el color y la música añade brillo y pulsos según la fuerza del ritmo.
- Sincronización independiente solo con la pantalla o solo con la música.
- Automatizaciones por hora, aplicación en primer plano, inactividad, conexión de la tira y eventos de Windows.
- Acciones rápidas en la bandeja y atajos globales opcionales.
- Copia portátil de escenas, reglas, grupos y ajustes sin direcciones de dispositivos ni secretos.
- Reglas Pro de encendido que pueden ejecutarse mediante Windows con LumaBLE cerrado.
- API local para controlar las luces desde un teléfono en la misma red.
- Home Assistant (Pro): la tira aparece en él como una luz mediante MQTT discovery.
- Lectura del estado: en los controladores que lo permiten, LumaBLE muestra lo que la tira está
  mostrando de verdad, incluidos los cambios hechos con su mando o con la app del fabricante.
- Protección de instancia única: una segunda apertura trae la ventana existente al frente.
- Exportación de diagnósticos para controladores no compatibles y problemas BLE.
- **Comprobar mi tira**: guarda un informe del controlador seleccionado sin direcciones Bluetooth
  ni dispositivos cercanos. Con una Govee H617A conectada también puedes comprobar si cambia el color.
- Idiomas de interfaz: inglés, ruso, español y chino, con detección automática en el primer inicio.

## Controladores compatibles

- Controladores compatibles con BLEDOM / ELK-BLEDOM.
- Govee H617A por Bluetooth: color de la tira completa, brillo, 34 escenas integradas y 14 patrones
  DIY que reproduce la propia tira. Su estado se lee de vuelta.
- Controladores BLE Magic Home / MagicLight.
- Controladores BLE BanlanX SP61x / SP62x.
- Controladores BLE compatibles con Triones / Happy Lighting.

### Experimental

Escritos a partir de descripciones publicadas de los protocolos y todavía sin probar en el propio
hardware. LumaBLE los marca como experimentales; cualquier informe de lo que funciona y lo que no es
muy bienvenido.

- ELK-BLEDOB, ELK-BLEDOM0E, ELK-BLEDDM, ELK-LAMPL, ELK-BULB, MELK, JACKYLED, XROCKER y LEDBLE, cada
  uno con sus propios bytes de comando.
- Otras luces Govee H6xxx por Bluetooth: encendido, brillo y color de la tira completa.
- Zengge LEDnetWF Mini RGB (modelo 0x33, versiones de protocolo 5 y 6): encendido, brillo y color
  de toda la tira. Inicia un escaneo para identificar el modelo.
- La lectura del estado de los controladores Triones y Magic Home, y el LED blanco de los que
  informan de uno (RGBW o RGB/W).

### Reconocidos, sin control todavía

- **BanlanX SP630E y otros modelos Zengge LEDnetWF**: LumaBLE los reconoce sin enviar comandos.

## Primeros pasos en Windows

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

Herramientas para tests y builds de release:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

## Ejecutar

```powershell
.\run_app.bat
```

## Tests

```powershell
.\.venv311\Scripts\python.exe -m pytest
```

```powershell
.\.venv311\Scripts\python.exe -m ruff check .
```

## Datos de la aplicación

Los datos de la aplicación se guardan en la carpeta estándar de datos de usuario mediante
`platformdirs`. En Windows normalmente es:

```text
%APPDATA%\LumaBLE
```

Las traducciones personalizadas se pueden añadir como archivos JSON en:

```text
%APPDATA%\LumaBLE\i18n
```

La carpeta local `data/` solo se usa como fuente legacy para migrar perfiles/configuración antiguos
de desarrollo. No debe incluirse en commits ni en archivos públicos.

## Reportar problemas

Cuando reportes un bug o un controlador no compatible, incluye:

- Versión de Windows.
- Versión de LumaBLE.
- Nombre del controlador mostrado en la aplicación.
- Qué intentaste hacer.
- Qué ocurrió en su lugar.
- Informe de diagnóstico, si es posible.

Para exportar diagnósticos:

1. Abre LumaBLE.
2. Abre Diagnóstico del dispositivo.
3. Pulsa Copiar diagnóstico o Exportar diagnóstico.
4. Pega el informe en el issue de GitHub o adjunta el archivo `.txt` exportado.
