"""MicroPython on XIAO ESP32S3. Run manually over USB with the Rev B panel."""

from time import sleep_ms

from machine import I2C, I2S, Pin


def panel(bus, display=False, polls=50):
    devices = bus.scan()
    print("I2C", [hex(x) for x in devices])
    if 0x50 in devices:
        print("EEPROM bytes read", len(bus.readfrom_mem(0x50, 0, 16, addrsize=16)))
    if display:
        from ssd1306 import SSD1306_I2C

        oled = SSD1306_I2C(128, 64, bus, addr=0x3C)
    if 0x20 not in devices:
        raise OSError("Missing TCA9534 at 0x20")
    bus.writeto_mem(0x20, 1, b"\x00")
    bus.writeto_mem(0x20, 3, b"\x03")
    last = None
    for _ in range(polls):
        keys = (~bus.readfrom_mem(0x20, 0, 1)[0]) & 3
        if last != keys:
            print("Buttons", keys)
            if display:
                oled.fill(0)
                oled.text("XIAO MEDIA", 8, 8)
                oled.text(f"Keys: {keys}", 8, 32)
                oled.show()
            last = keys
        sleep_ms(100)


def audio_test(play=False):
    # Hold DIN low while capturing with the shared clocks.
    Pin(8, Pin.OUT, value=0)
    data = bytearray(2048)
    stream = I2S(
        0,
        sck=Pin(1),
        ws=Pin(2),
        sd=Pin(8 if play else 4),
        mode=I2S.TX if play else I2S.RX,
        bits=32,
        format=I2S.STEREO,
        rate=32000,
        ibuf=8192,
    )
    try:
        if play:
            # One low-level bipolar pulse on the left channel, surrounded by zeros.
            stream.write(data)
            data[3] = 1
            data[11] = 255
            stream.write(data)
            data[3] = data[11] = 0
            for _ in range(8):
                stream.write(data)
        else:
            for _ in range(32):
                n = stream.readinto(data)
            print("Left sample diversity", len(set(data[2:n:8])))
    finally:
        stream.deinit()
        Pin(8, Pin.OUT, value=0)


if __name__ == "__main__":
    panel(I2C(0, sda=Pin(5), scl=Pin(6), freq=100000))
    audio_test()
