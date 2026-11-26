/* ghostlink.h - constants and public functions of the GhostLink protocol (ghostlink.c).
   ESD ET3289 project, Batch F - Varad Bhoir (45), Ubaid Tukdi (40), Sammyag Solanki (24)

   Frame: A5 5A | VER TYPE SEQ(2) LEN(2) | payload (0..64) | CRC32 (4)
   Multi-byte fields are little-endian. CRC covers VER..payload. */
#ifndef GHOSTLINK_H
#define GHOSTLINK_H
#include <stdint.h>

#define GL_VER          1u        // frames with another version are ignored
#define GL_MAX_PAYLOAD  64u       // keeps the RAM buffers small
#define GL_FILE_MAX     16384u    // 16 KB file buffer in RAM
#define GL_READ_MAX     60u       // max bytes per READ (reply = 2 + 60 <= 64 payload)
#define GL_FRAME_TIMEOUT_MS 200u  // drop a half-received frame after 200 ms of silence
// Max Go-Back-N window. W frames of up to 76 bytes can arrive back to back and must fit
// in the UART ring (1024 slots, 1023 usable) while the main loop is busy:
// 8 x 76 = 608, plus one duplicated frame (76) = 684 < 1023.
#define GL_MAX_WINDOW   8u
#define GL_BENCH_RUNS   100u      // CRC runs per GL_BENCH_REQ (well under the 0.3 s PC timeout)

// Frame types (TYPE byte)
enum {
    GL_DATA = 0x01, GL_ACK = 0x02, GL_NACK = 0x03,    // chunk, accepted, rejected (+ reason)
    GL_STATS_REQ = 0x10, GL_STATS_RSP = 0x11,
    GL_RESET = 0x20, GL_FILE_START = 0x30,            // drop session, announce file size
    GL_READ_REQ = 0x40, GL_READ_RSP = 0x41,
    GL_BENCH_REQ = 0x50, GL_BENCH_RSP = 0x51
};

// NACK reasons (one payload byte). Values are fixed by the protocol document, not consecutive.
// NACK_CRC = 1: checksum mismatch.   NACK_UNKNOWN_TYPE = 4: unknown TYPE.
// NACK_SEQ = 6: DATA with wrong sequence number.   NACK_TOO_BIG = 7: file over 16 KB, or more data than announced.
// NACK_BAD_RANGE = 8: bad length in FILE_START/READ_REQ, or reading bytes we do not hold.
enum {
    NACK_CRC = 1, NACK_UNKNOWN_TYPE = 4, NACK_SEQ = 6, NACK_TOO_BIG = 7, NACK_BAD_RANGE = 8
};

uint32_t gl_crc32(const uint8_t *data, uint32_t len);
void gl_init(void);       // reset state, run self-test, call once
void gl_poll(void);       // call from the main loop

#endif
