# Makefile para ipod_timesync (macOS)

CXXFLAGS += -std=c++17 -O2 -Wall -Wextra $(shell pkg-config --cflags libusb-1.0)
LDLIBS   += $(shell pkg-config --libs libusb-1.0)

TARGET = ipod_timesync
SRC    = ipod_timesync.cpp

.PHONY: all sync deps clean

all: $(TARGET)

$(TARGET): $(SRC)
	$(CXX) $(CXXFLAGS) -o $@ $< $(LDLIBS)

# Compila (si hace falta), desmonta el iPod y sincroniza la hora
sync: $(TARGET)
	chmod +x ipod-sync.sh
	./ipod-sync.sh

# Instala las dependencias con Homebrew
deps:
	brew install libusb pkg-config

clean:
	rm -f $(TARGET)
