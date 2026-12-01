#include <Arduino.h>
#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <esp_camera.h>
#include <time.h>
#include "secrets.h"
#include "cloud_ca.h"

// AI Thinker ESP32-CAM. Do not use the microSD slot with GPIO4 flash.
constexpr int FLASH_PIN=4;
int fps=1, resolution=1, brightness=0, contrast=0;
bool flashOn=false;
uint32_t lastOK=0, lastWiFiTry=0, nextFrame=0;
int failures=0;
String endpoint, auth;

void setFlash(bool on){
  flashOn=on;
  digitalWrite(FLASH_PIN,on?HIGH:LOW);
}

bool initCamera(){
  camera_config_t c={};
  c.ledc_channel=LEDC_CHANNEL_0; c.ledc_timer=LEDC_TIMER_0;
  c.pin_d0=5; c.pin_d1=18; c.pin_d2=19; c.pin_d3=21;
  c.pin_d4=36; c.pin_d5=39; c.pin_d6=34; c.pin_d7=35;
  c.pin_xclk=0; c.pin_pclk=22; c.pin_vsync=25; c.pin_href=23;
  c.pin_sccb_sda=26; c.pin_sccb_scl=27; c.pin_pwdn=32; c.pin_reset=-1;
  c.xclk_freq_hz=20000000; c.pixel_format=PIXFORMAT_JPEG;
  c.frame_size=psramFound()?FRAMESIZE_VGA:FRAMESIZE_QVGA;
  c.jpeg_quality=15; c.fb_count=1;
  c.fb_location=psramFound()?CAMERA_FB_IN_PSRAM:CAMERA_FB_IN_DRAM;
  c.grab_mode=CAMERA_GRAB_WHEN_EMPTY;
  esp_err_t err=esp_camera_init(&c);
  if(err!=ESP_OK){Serial.printf("Camera init error 0x%x\n",err);return false;}
  sensor_t* s=esp_camera_sensor_get();
  if(!s || s->set_framesize(s,FRAMESIZE_QVGA)!=0) return false;
  return true;
}

bool applyControls(const String& reply){
  int f,r,b,c,n;
  if(sscanf(reply.c_str(),"%d %d %d %d %d",&f,&r,&b,&c,&n)!=5) return false;
  if(f<0||f>1||r<0||r>2||b< -2||b>2||c< -2||c>2||n<1||n>3) return false;
  sensor_t* s=esp_camera_sensor_get();
  if(!s) return false;
  framesize_t sizes[]={FRAMESIZE_QQVGA,FRAMESIZE_QVGA,FRAMESIZE_VGA};
  if(!psramFound() && r==2) r=1;
  if(r!=resolution && s->set_framesize(s,sizes[r])==0) resolution=r;
  if(b!=brightness && s->set_brightness(s,b)==0) brightness=b;
  if(c!=contrast && s->set_contrast(s,c)==0) contrast=c;
  fps=n; setFlash(f==1); return true;
}

void setup(){
  Serial.begin(115200); pinMode(FLASH_PIN,OUTPUT); setFlash(false);
  if(!initCamera()){delay(5000); ESP.restart();}
  endpoint=String(CLOUD_URL); while(endpoint.endsWith("/")) endpoint.remove(endpoint.length()-1);
  if(!endpoint.startsWith("https://")){Serial.println("HTTPS URL required");while(true)delay(1000);}
  endpoint+="/device/frame"; auth=String("Bearer ")+DEVICE_TOKEN;
  WiFi.mode(WIFI_STA); WiFi.setAutoReconnect(true); WiFi.setSleep(false);
  WiFi.begin(WIFI_NAME,WIFI_PASSWORD); lastWiFiTry=millis();
  configTime(0,0,"pool.ntp.org","time.google.com","time.cloudflare.com");
  Serial.println("Sentinel CAM: connecting to Wi-Fi and syncing clock...");
}

void loop(){
  uint32_t now=millis();
  if(flashOn && now-lastOK>8000) setFlash(false);
  if(WiFi.status()!=WL_CONNECTED){
    setFlash(false);
    if(now-lastWiFiTry>=10000){lastWiFiTry=now;WiFi.reconnect();Serial.println("Wi-Fi reconnecting...");}
    delay(250);return;
  }
  if(time(nullptr)<1700000000){
    setFlash(false);Serial.println("Waiting for NTP (needed for TLS)");delay(2000);return;
  }
  if((int32_t)(now-nextFrame)<0){delay(10);return;}
  camera_fb_t* fb=esp_camera_fb_get();
  if(!fb){setFlash(false);Serial.println("Capture failed");if(++failures>=10)ESP.restart();delay(1000);return;}
  WiFiClientSecure client; client.setCACert(CLOUD_CA); client.setHandshakeTimeout(6);
  HTTPClient http; http.setConnectTimeout(5000);http.setTimeout(6000);
  int code=-1; String reply;
  if(http.begin(client,endpoint)){
    http.addHeader("Content-Type","image/jpeg");
    http.addHeader("Authorization",auth);
    http.addHeader("X-Flash",flashOn?"1":"0");
    code=http.POST(fb->buf,fb->len);
    if(code==200) reply=http.getString();
    http.end();
  }
  esp_camera_fb_return(fb);client.stop();
  if(code==200 && applyControls(reply)){
    lastOK=millis();failures=0;
    static uint32_t lastLog=0;
    if(millis()-lastLog>5000){lastLog=millis();Serial.printf("Cloud online | IP: %s | free heap: %u\n",WiFi.localIP().toString().c_str(),ESP.getFreeHeap());}
    nextFrame=now+1000/fps;
  }else{
    setFlash(false);Serial.printf("Cloud error: %d\n",code);
    // Back off during cloud restarts or network failures.
    failures++;nextFrame=millis()+min(10000,1000*min(failures,10));
  }
}
