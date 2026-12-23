// 防瞌睡守護者 — UNO Q MCU 端（STM32U585）
// 負責：即時驅動 8x13 LED 點陣與 RGB LED4
//   draw(frame)   Python 傳來 104 個位元組的畫面
//   set_rgb(c)    0=關 1=紅 2=綠 3=藍 4=黃
//   set_alarm(on) 開啟後由 MCU 自己以 2Hz 閃爍警告（不用等 Linux 端）

#include <Arduino_RouterBridge.h>
#include <Arduino_LED_Matrix.h>
#include <vector>

Arduino_LED_Matrix matrix;

const uint8_t FRAME_SIZE = 8 * 13;
uint8_t frame[FRAME_SIZE] = {0};

// 警告圖示「!」與反白版本
const char* ALERT[8] = {
  "......#......",
  ".....###.....",
  ".....###.....",
  ".....###.....",
  "......#......",
  ".............",
  "......#......",
  "............."
};
uint8_t alertFrame[FRAME_SIZE];
uint8_t alertInv[FRAME_SIZE];

volatile bool alarmOn = false;
int rgbColor = 0;
unsigned long lastToggle = 0;
bool phase = false;

void setup() {
  for (int r = 0; r < 8; r++) {
    for (int c = 0; c < 13; c++) {
      bool on = ALERT[r][c] == '#';
      alertFrame[r * 13 + c] = on ? 255 : 0;
      alertInv[r * 13 + c] = on ? 0 : 255;
    }
  }

  matrix.begin();
  matrix.setGrayscaleBits(8);
  matrix.clear();

  pinMode(LED4_R, OUTPUT);
  pinMode(LED4_G, OUTPUT);
  pinMode(LED4_B, OUTPUT);
  writeRgb(0);

  Bridge.begin();
  Bridge.provide("draw", draw);
  Bridge.provide("set_rgb", set_rgb);
  Bridge.provide("set_alarm", set_alarm);
}

void loop() {
  if (alarmOn) {
    // 每 250ms 切換一次（2 次閃爍/秒），紅燈同步閃
    if (millis() - lastToggle >= 250) {
      lastToggle = millis();
      phase = !phase;
      writeRgb(phase ? 1 : 0);
    }
    matrix.draw(phase ? alertInv : alertFrame);
  } else {
    matrix.draw(frame);
  }
  delay(10);
}

void draw(std::vector<uint8_t> newFrame) {
  size_t len = min(newFrame.size(), (size_t)FRAME_SIZE);
  memcpy(frame, newFrame.data(), len);
}

void set_rgb(int color) {
  rgbColor = color;
  if (!alarmOn) writeRgb(color);
}

void set_alarm(bool on) {
  alarmOn = on;
  if (!on) writeRgb(rgbColor);
}

// LED4 是低電位點亮
void writeRgb(int color) {
  bool r = (color == 1 || color == 4);
  bool g = (color == 2 || color == 4);
  bool b = (color == 3);
  digitalWrite(LED4_R, r ? LOW : HIGH);
  digitalWrite(LED4_G, g ? LOW : HIGH);
  digitalWrite(LED4_B, b ? LOW : HIGH);
}
