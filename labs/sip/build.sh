#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-or-later
# Execute in a fresh non-root, offline Linux ARM64 build container.
# /project is this checkout, /host is its pinned, DMR-only Host source.
# /lab contains the two upstream archives. Do not mount a live system root.
set -eu
[ "$(id -u)" != 0 ] && [ "$(uname -m)" = aarch64 ] || exit 1
python3 -I -B -c 'import socket,sys; sys.exit(socket.if_nameindex()!=[(1,"lo")])'
export LC_ALL=C
cd /lab
sha256sum -c - <<'HASHES'
4512986904118f7e3eefeaf087c118662eac62f03bbc737df34266a3b81862a3  pj.tar.gz
a63de0fcf9dc95ab199f91929e0d0a6c93e83bf32857b276158f578fd9e14695  codec.tar.gz
HASHES
mkdir /lab/native /tmp/pj /tmp/codec /tmp/stage /tmp/hosttest
out=/lab/native
src=/project/labs/sip
tar xf /lab/pj.tar.gz -C /tmp/pj --strip-components=1
tar xf /lab/codec.tar.gz -C /tmp/codec --strip-components=1
cd /tmp/pj
{ ./configure --disable-video --disable-sound --disable-opencore-amr --disable-silk --disable-libyuv --disable-ffmpeg --disable-v4l2 --disable-libwebrtc --disable-sdl --disable-openh264 --disable-vpx --disable-speex-aec --disable-gsm-codec --disable-ilbc-codec --disable-g722-codec --disable-g7221-codec --disable-speex-codec --disable-l16-codec --disable-opus --disable-ssl --disable-srtp && make dep -j6 && make lib -j8 && make install DESTDIR=/tmp/stage; } >/tmp/compile.log 2>&1 || { tail -n 22 /tmp/compile.log; exit 1; }
pc=/tmp/stage/usr/local/lib/pkgconfig/libpjproject.pc
flags=$(sed -n -e "s/^Cflags: //p" -e "s/^Libs: //p" -e "s/^Libs.private: //p" "$pc" | sed "s:/usr/local:/tmp/stage/usr/local:g")
gcc -O2 -Wall "$src/sip_peer.c" -o "$out/sip-peer" $flags
gcc -O2 -Wall "$src/subscriber.c" -o "$out/subscriber" $flags
cd /tmp/codec
cp "$src/air.cpp" .
make -j6 OPENDMR_SRCS=air.cpp libopendmr.so >/tmp/air.log 2>&1 || { tail -20 /tmp/air.log; exit 1; }
cp libopendmr.so "$out/air.so"
cd /tmp/hosttest
mkdir nlohmann
echo 'namespace nlohmann { class json; }' > nlohmann/json.hpp
for f in DMRFullLC DMRLC DMRSlotType DMREMB DMREmbeddedData QR1676 BPTC19696 Hamming RS129 Golay2087 CRC Sync Utils
do
  echo /host/$f.cpp
done | xargs -P6 -n1 g++ -include ctime -I/host -I. -O1 -std=c++17 -c
g++ -include ctime -I/host -I. -std=c++17 "$src/templates.cpp" ./*.o -o "$out/templates"
gcc -shared -fPIC /project/scripts/test-fixtures/pty-modem-lines.c -ldl -o "$out/pty.so"
python3 -B /project/scripts/build-recording-decoder.py --output /tmp/decoder
cp /tmp/decoder/libdmr-audio.so "$out/"
python3 -B "$src/stage.py" --native "$out" --out /lab/check
