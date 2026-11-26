/* ghostlink.c - receiver side of the GhostLink protocol: framing, CRC32, ACK/NACK,
   Stop-and-Wait / Go-Back-N sequence logic, duplicate handling, 16 KB file buffer,
   readback and statistics. Wire format is in docs/PROTOCOL.md.
   ESD ET3289 project, Batch F - Varad Bhoir (45), Ubaid Tukdi (40), Sammyag Solanki (24)

   Frame: A5 5A | VER TYPE SEQ(2) LEN(2) | payload | CRC32(4). CRC covers VER..payload.
   gl_poll() pulls bytes from the UART ring, on_byte() assembles frames, frame_done()
   checks the CRC and answers. LED codes come from led.c via led_error()/led_event(). */
#include "ghostlink.h"
#include "uart.h"
#include "led.h"
#include <string.h>

/* ---------- counters (STATS_RSP order, see PROTOCOL.md) ---------- */
// Enum index = position in stats[] = position of the 32-bit value in the STATS reply.
//   S_FRAMES_OK  CRC ok                      S_CRC_ERR  CRC wrong
//   S_INVALID    bad version, too-long length or unknown type
//   S_DUP        duplicate DATA (same seq again)       S_SEQ_ERR  DATA with wrong seq
//   S_TIMEOUT    half frames dropped after 200 ms of silence
//   S_ACKS / S_NACKS  replies sent       S_CHUNKS / S_BYTES  DATA chunks / bytes accepted this session
//   S_DATA_CRC   CRC32 over accepted payload bytes (filled in on request)
//   S_RING_DROPS / S_OVERRUNS  bytes lost in uart.c
//   S_COUNT      number of counters (13), array size
enum {
    S_FRAMES_OK, S_CRC_ERR, S_INVALID, S_DUP, S_SEQ_ERR, S_TIMEOUT,
    S_ACKS, S_NACKS, S_CHUNKS, S_BYTES, S_DATA_CRC, S_RING_DROPS, S_OVERRUNS, S_COUNT
};
static uint32_t stats[S_COUNT];

/* ---------- session state ---------- */
// session = one file transfer, from FILE_START (or RESET) to the next one
static uint16_t expected;          /* next DATA seq we want */
static uint16_t last;              /* last accepted DATA seq */
static uint8_t  have_last;         /* 0 until the first DATA is accepted */
static uint32_t data_crc_state;    /* running CRC over accepted payloads (pre-final-xor) */
// Sender window W, set by the optional 1-byte RESET payload.
// 1 = Stop-and-Wait (default), 2..GL_MAX_WINDOW = Go-Back-N. Only RESET changes it, not FILE_START.
static uint8_t  window = 1;

// File is kept in RAM so it can be read back. Fixed size, no malloc.
static uint8_t  file_buf[GL_FILE_MAX];
static uint32_t file_size;         /* announced by FILE_START */
static uint8_t  file_active;       // 1 after a valid FILE_START

/* ---------- receive state machine ---------- */
#define HDR_LEN 6u                 /* VER TYPE SEQ(2) LEN(2) */
static uint8_t  rx_state;          /* 0 wait A5, 1 wait 5A, 2 collecting body */
// body = everything after A5 5A: header (6) + payload (up to 64) + CRC (4)
static uint8_t  body[HDR_LEN + GL_MAX_PAYLOAD + 4u];
static uint32_t body_len, body_need;   // collected so far / needed in total
static uint32_t last_byte_ms;          // for the frame timeout

/* ---------- CRC-32/IEEE ---------- */
// Two implementations, same result. Default is the table version; build.ps1 -CrcBitwise
// selects the bit-by-bit one so GL_BENCH_REQ can compare the speed.
#ifdef GL_CRC_BITWISE
#define GL_CRC_IMPL 0u                 // reported in BENCH_RSP: 0 = bitwise
// Bit by bit, no table, 8 shift/XOR steps per byte. CRC-32/IEEE (same as zlib), reflected.
static uint32_t crc_update(uint32_t crc, const uint8_t *p, uint32_t n)
{
    while (n--) {
        crc ^= *p++;
        for (int k = 0; k < 8; k++)
            crc = (crc & 1u) ? (crc >> 1) ^ 0xEDB88320u : crc >> 1;
    }
    return crc;
}
#else
#define GL_CRC_IMPL 1u                 // reported in BENCH_RSP: 1 = table
// Table version: crc_table[i] = result of the 8 bit steps above for byte value i.
// 1 KB, const so it stays in flash. Generated with the bitwise loop for i = 0..255.
static const uint32_t crc_table[256] = {
    0x00000000u, 0x77073096u, 0xEE0E612Cu, 0x990951BAu, 0x076DC419u, 0x706AF48Fu,
    0xE963A535u, 0x9E6495A3u, 0x0EDB8832u, 0x79DCB8A4u, 0xE0D5E91Eu, 0x97D2D988u,
    0x09B64C2Bu, 0x7EB17CBDu, 0xE7B82D07u, 0x90BF1D91u, 0x1DB71064u, 0x6AB020F2u,
    0xF3B97148u, 0x84BE41DEu, 0x1ADAD47Du, 0x6DDDE4EBu, 0xF4D4B551u, 0x83D385C7u,
    0x136C9856u, 0x646BA8C0u, 0xFD62F97Au, 0x8A65C9ECu, 0x14015C4Fu, 0x63066CD9u,
    0xFA0F3D63u, 0x8D080DF5u, 0x3B6E20C8u, 0x4C69105Eu, 0xD56041E4u, 0xA2677172u,
    0x3C03E4D1u, 0x4B04D447u, 0xD20D85FDu, 0xA50AB56Bu, 0x35B5A8FAu, 0x42B2986Cu,
    0xDBBBC9D6u, 0xACBCF940u, 0x32D86CE3u, 0x45DF5C75u, 0xDCD60DCFu, 0xABD13D59u,
    0x26D930ACu, 0x51DE003Au, 0xC8D75180u, 0xBFD06116u, 0x21B4F4B5u, 0x56B3C423u,
    0xCFBA9599u, 0xB8BDA50Fu, 0x2802B89Eu, 0x5F058808u, 0xC60CD9B2u, 0xB10BE924u,
    0x2F6F7C87u, 0x58684C11u, 0xC1611DABu, 0xB6662D3Du, 0x76DC4190u, 0x01DB7106u,
    0x98D220BCu, 0xEFD5102Au, 0x71B18589u, 0x06B6B51Fu, 0x9FBFE4A5u, 0xE8B8D433u,
    0x7807C9A2u, 0x0F00F934u, 0x9609A88Eu, 0xE10E9818u, 0x7F6A0DBBu, 0x086D3D2Du,
    0x91646C97u, 0xE6635C01u, 0x6B6B51F4u, 0x1C6C6162u, 0x856530D8u, 0xF262004Eu,
    0x6C0695EDu, 0x1B01A57Bu, 0x8208F4C1u, 0xF50FC457u, 0x65B0D9C6u, 0x12B7E950u,
    0x8BBEB8EAu, 0xFCB9887Cu, 0x62DD1DDFu, 0x15DA2D49u, 0x8CD37CF3u, 0xFBD44C65u,
    0x4DB26158u, 0x3AB551CEu, 0xA3BC0074u, 0xD4BB30E2u, 0x4ADFA541u, 0x3DD895D7u,
    0xA4D1C46Du, 0xD3D6F4FBu, 0x4369E96Au, 0x346ED9FCu, 0xAD678846u, 0xDA60B8D0u,
    0x44042D73u, 0x33031DE5u, 0xAA0A4C5Fu, 0xDD0D7CC9u, 0x5005713Cu, 0x270241AAu,
    0xBE0B1010u, 0xC90C2086u, 0x5768B525u, 0x206F85B3u, 0xB966D409u, 0xCE61E49Fu,
    0x5EDEF90Eu, 0x29D9C998u, 0xB0D09822u, 0xC7D7A8B4u, 0x59B33D17u, 0x2EB40D81u,
    0xB7BD5C3Bu, 0xC0BA6CADu, 0xEDB88320u, 0x9ABFB3B6u, 0x03B6E20Cu, 0x74B1D29Au,
    0xEAD54739u, 0x9DD277AFu, 0x04DB2615u, 0x73DC1683u, 0xE3630B12u, 0x94643B84u,
    0x0D6D6A3Eu, 0x7A6A5AA8u, 0xE40ECF0Bu, 0x9309FF9Du, 0x0A00AE27u, 0x7D079EB1u,
    0xF00F9344u, 0x8708A3D2u, 0x1E01F268u, 0x6906C2FEu, 0xF762575Du, 0x806567CBu,
    0x196C3671u, 0x6E6B06E7u, 0xFED41B76u, 0x89D32BE0u, 0x10DA7A5Au, 0x67DD4ACCu,
    0xF9B9DF6Fu, 0x8EBEEFF9u, 0x17B7BE43u, 0x60B08ED5u, 0xD6D6A3E8u, 0xA1D1937Eu,
    0x38D8C2C4u, 0x4FDFF252u, 0xD1BB67F1u, 0xA6BC5767u, 0x3FB506DDu, 0x48B2364Bu,
    0xD80D2BDAu, 0xAF0A1B4Cu, 0x36034AF6u, 0x41047A60u, 0xDF60EFC3u, 0xA867DF55u,
    0x316E8EEFu, 0x4669BE79u, 0xCB61B38Cu, 0xBC66831Au, 0x256FD2A0u, 0x5268E236u,
    0xCC0C7795u, 0xBB0B4703u, 0x220216B9u, 0x5505262Fu, 0xC5BA3BBEu, 0xB2BD0B28u,
    0x2BB45A92u, 0x5CB36A04u, 0xC2D7FFA7u, 0xB5D0CF31u, 0x2CD99E8Bu, 0x5BDEAE1Du,
    0x9B64C2B0u, 0xEC63F226u, 0x756AA39Cu, 0x026D930Au, 0x9C0906A9u, 0xEB0E363Fu,
    0x72076785u, 0x05005713u, 0x95BF4A82u, 0xE2B87A14u, 0x7BB12BAEu, 0x0CB61B38u,
    0x92D28E9Bu, 0xE5D5BE0Du, 0x7CDCEFB7u, 0x0BDBDF21u, 0x86D3D2D4u, 0xF1D4E242u,
    0x68DDB3F8u, 0x1FDA836Eu, 0x81BE16CDu, 0xF6B9265Bu, 0x6FB077E1u, 0x18B74777u,
    0x88085AE6u, 0xFF0F6A70u, 0x66063BCAu, 0x11010B5Cu, 0x8F659EFFu, 0xF862AE69u,
    0x616BFFD3u, 0x166CCF45u, 0xA00AE278u, 0xD70DD2EEu, 0x4E048354u, 0x3903B3C2u,
    0xA7672661u, 0xD06016F7u, 0x4969474Du, 0x3E6E77DBu, 0xAED16A4Au, 0xD9D65ADCu,
    0x40DF0B66u, 0x37D83BF0u, 0xA9BCAE53u, 0xDEBB9EC5u, 0x47B2CF7Fu, 0x30B5FFE9u,
    0xBDBDF21Cu, 0xCABAC28Au, 0x53B39330u, 0x24B4A3A6u, 0xBAD03605u, 0xCDD70693u,
    0x54DE5729u, 0x23D967BFu, 0xB3667A2Eu, 0xC4614AB8u, 0x5D681B02u, 0x2A6F2B94u,
    0xB40BBE37u, 0xC30C8EA1u, 0x5A05DF1Bu, 0x2D02EF8Du,
};

// Same interface as the bitwise version, one lookup per byte.
static uint32_t crc_update(uint32_t crc, const uint8_t *p, uint32_t n)
{
    while (n--)
        crc = crc_table[(crc ^ *p++) & 0xFFu] ^ (crc >> 8);
    return crc;
}
#endif

// Full CRC-32: start value and final XOR are both 0xFFFFFFFF.
uint32_t gl_crc32(const uint8_t *data, uint32_t len)
{
    return crc_update(0xFFFFFFFFu, data, len) ^ 0xFFFFFFFFu;
}

// Little-endian helpers (low byte first on the wire). Byte-wise so alignment does not matter.
static void put16(uint8_t *p, uint16_t v) { p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); }
static void put32(uint8_t *p, uint32_t v) { for (int i = 0; i < 4; i++) p[i] = (uint8_t)(v >> (8 * i)); }
static uint16_t get16(const uint8_t *p) { return (uint16_t)(p[0] | (p[1] << 8)); }
static uint32_t get32(const uint8_t *p) { return p[0] | (p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24); }

// Build one frame and send it. seq is normally copied from the request.
static void send_frame(uint8_t type, uint16_t seq, const uint8_t *payload, uint16_t len)
{
    uint8_t f[2 + HDR_LEN + GL_MAX_PAYLOAD + 4];   // marker 2 + header 6 + payload 64 + CRC 4
    f[0] = 0xA5; f[1] = 0x5A;
    f[2] = GL_VER; f[3] = type;
    put16(&f[4], seq);
    put16(&f[6], len);
    if (len) memcpy(&f[8], payload, len);
    // CRC starts after the marker
    put32(&f[8 + len], gl_crc32(&f[2], HDR_LEN + len));
    uart_write(f, 2u + HDR_LEN + len + 4u);
}

// ACK: no payload
static void send_ack(uint16_t seq)  { stats[S_ACKS]++; send_frame(GL_ACK, seq, 0, 0); }
// NACK: one-byte reason (NACK_*), also queues the LED error code
static void send_nack(uint16_t seq, uint8_t reason) { stats[S_NACKS]++; led_error(reason); send_frame(GL_NACK, seq, &reason, 1); }

// Forget the current transfer. Called at start-up, on RESET and on a valid FILE_START.
static void session_reset(void)
{
    expected = 0; last = 0; have_last = 0;        // first DATA of a session has seq 0
    data_crc_state = 0xFFFFFFFFu;
    file_size = 0; file_active = 0;
    stats[S_CHUNKS] = 0; stats[S_BYTES] = 0;      // per-session only, error counters keep counting
}

// DATA frame (already CRC-checked). Answers with ACK, NACK, or in the Go-Back-N
// out-of-order case nothing.
static void on_data(uint16_t seq, const uint8_t *p, uint16_t len)
{
    if (seq == expected) {
        uint32_t off = stats[S_BYTES];                // bytes stored so far = where this chunk goes
        if (file_active) {
            if (off + len > file_size) { send_nack(seq, NACK_TOO_BIG); return; }  /* buffer can never overflow */
            memcpy(&file_buf[off], p, len);
        }
        data_crc_state = crc_update(data_crc_state, p, len);
        stats[S_CHUNKS]++;
        stats[S_BYTES] += len;
        last = seq; have_last = 1;
        expected++;
        send_ack(seq);
        // file complete
        if (file_active && stats[S_BYTES] == file_size) led_event(LED_DONE);
    } else if (window == 1) {
        // Stop-and-Wait (W = 1)
        if (have_last && seq == last) {
            // duplicate: our ACK was lost or late. ACK again, but do not store it twice.
            stats[S_DUP]++;                    /* our ACK was probably lost: re-ACK, do not store again */
            send_ack(seq);
        } else {
            // neither expected nor last: frame skipped or out of order
            stats[S_SEQ_ERR]++;
            send_nack(seq, NACK_SEQ);
        }
    } else {
        // Go-Back-N (W > 1)
        // d = distance of seq ahead of expected, 16-bit so it survives the wrap 65535 -> 0.
        // d >= 0x8000 means seq is behind expected.
        uint16_t d = (uint16_t)(seq - expected);
        if (d >= 0x8000u && have_last) {
            // old frame already stored (sender went back or our ACK was lost): re-ACK, do not store
            stats[S_DUP]++;
            send_ack(seq);
        } else if (d < window) {
            // inside the window but an earlier frame was lost. Normal in Go-Back-N, the sender
            // goes back. Discard and count, no NACK and no LED code (it would blink after every loss).
            stats[S_SEQ_ERR]++;
        } else {
            // beyond the window: a correct sender never does this, so NACK 6 + LED code
            stats[S_SEQ_ERR]++;
            send_nack(seq, NACK_SEQ);
        }
    }
}

// A whole frame is in body[]: check CRC, act on TYPE, reply.
// body: [0]=VER [1]=TYPE [2..3]=SEQ [4..5]=LEN [6..]=payload, then CRC (4 bytes)
static void frame_done(void)
{
    uint8_t  type = body[1];
    uint16_t seq  = get16(&body[2]);
    uint16_t len  = get16(&body[4]);
    const uint8_t *p = &body[HDR_LEN];                // payload

    if (gl_crc32(body, HDR_LEN + len) != get32(&body[HDR_LEN + len])) {
        stats[S_CRC_ERR]++;
        send_nack(seq, NACK_CRC);          /* seq here is untrusted */
        // seq may be damaged too, the sender retries on timeout anyway
        return;
    }
    stats[S_FRAMES_OK]++;

    switch (type) {
    case GL_DATA:
        on_data(seq, p, len);
        break;
    case GL_RESET:
        // optional 1-byte payload = window size W. None, 0 or 1 = Stop-and-Wait.
        if (len > 1 || (len == 1 && p[0] > GL_MAX_WINDOW)) { send_nack(seq, NACK_BAD_RANGE); break; }
        window = (len == 1 && p[0] > 1) ? p[0] : 1;
        session_reset();
        send_ack(seq);
        break;
    case GL_BENCH_REQ: {
        // CRC of a 64-byte buffer GL_BENCH_RUNS times, timed in CPU cycles. One byte changes per
        // run and the results are summed so the compiler cannot drop a run. (Sum, not XOR: CRC is
        // linear, so the XOR of these CRCs would always be 0.)
        // Reply: runs(4) cycles(4) sum_of_results(4) impl(1).
        uint8_t buf[GL_MAX_PAYLOAD];
        for (uint32_t i = 0; i < sizeof buf; i++) buf[i] = (uint8_t)(i * 7u);
        uint32_t fold = 0;
        uint32_t t0 = cycles_now();
        for (uint32_t r = 0; r < GL_BENCH_RUNS; r++) {
            buf[0] = (uint8_t)r;
            fold += gl_crc32(buf, sizeof buf);
        }
        uint32_t cycles = cycles_now() - t0;
        uint8_t r[13];
        put32(&r[0], GL_BENCH_RUNS); put32(&r[4], cycles); put32(&r[8], fold); r[12] = GL_CRC_IMPL;
        send_frame(GL_BENCH_RSP, seq, r, sizeof r);
        break;
    }
    case GL_FILE_START: {                  // payload = 4-byte file size
        if (len != 4) { send_nack(seq, NACK_BAD_RANGE); break; }
        uint32_t size = get32(p);
        if (size == 0) { send_nack(seq, NACK_BAD_RANGE); break; }
        if (size > GL_FILE_MAX) { send_nack(seq, NACK_TOO_BIG); break; }
        session_reset();
        file_size = size; file_active = 1;
        send_ack(seq);
        break;
    }
    case GL_READ_REQ: {                    // payload = offset(2) + count(2)
        if (len != 4) { send_nack(seq, NACK_BAD_RANGE); break; }
        uint16_t off = get16(p), cnt = get16(p + 2);
        // only bytes we hold: active file, 1..60 bytes, range inside what was received
        if (!file_active || cnt == 0 || cnt > GL_READ_MAX || (uint32_t)off + cnt > stats[S_BYTES]) {
            send_nack(seq, NACK_BAD_RANGE); break;
        }
        uint8_t r[2 + GL_READ_MAX];
        put16(r, off);                                  // reply = offset, then data
        memcpy(&r[2], &file_buf[off], cnt);
        send_frame(GL_READ_RSP, seq, r, (uint16_t)(2 + cnt));
        break;
    }
    case GL_STATS_REQ: {                   // the 13 counters
        uint8_t r[S_COUNT * 4];
        stats[S_DATA_CRC] = data_crc_state ^ 0xFFFFFFFFu;   // final XOR
        stats[S_RING_DROPS] = uart_ring_drops;
        stats[S_OVERRUNS] = uart_overruns;
        for (int i = 0; i < S_COUNT; i++) put32(&r[i * 4], stats[i]);
        send_frame(GL_STATS_RSP, seq, r, sizeof r);
        break;
    }
    default:                               // valid CRC, unknown TYPE
        stats[S_INVALID]++;
        send_nack(seq, NACK_UNKNOWN_TYPE);
        break;
    }
}

// Feed one received byte into the frame state machine (called by gl_poll()).
static void on_byte(uint8_t b)
{
    switch (rx_state) {
    case 0:                                    // hunting for A5
        if (b == 0xA5) rx_state = 1;
        break;
    case 1:                                    // got A5, expecting 5A
        if (b == 0x5A) { rx_state = 2; body_len = 0; body_need = HDR_LEN; }
        else if (b != 0xA5) rx_state = 0;      /* A5 A5 5A still syncs */
        break;
    default:                                   // state 2: collecting the body
        body[body_len++] = b;
        if (body_len == HDR_LEN) {             // header complete, LEN known
            uint16_t len = get16(&body[4]);
            if (body[0] != GL_VER || len > GL_MAX_PAYLOAD) {
                // Bad version or impossible length: the frame end is unknown and SEQ is not
                // trustworthy, so no NACK. Count it, resync on A5 5A, the sender retries on timeout.
                stats[S_INVALID]++;            /* frame end unknown, so stay silent */
                rx_state = 0;
                return;
            }
            body_need = HDR_LEN + len + 4u;    // header + payload + CRC
        }
        if (body_len == body_need) {
            rx_state = 0;                      // reset before frame_done()
            frame_done();
        }
        break;
    }
}

// Call once from main(). CRC self-test with the standard check string "123456789",
// which must give 0xCBF43926.
void gl_init(void)
{
    session_reset();
    if (gl_crc32((const uint8_t *)"123456789", 9) != 0xCBF43926u) {
        uart_puts("GHOSTLINK CRC SELFTEST FAIL\r\n");
        return;
    }
    uart_puts("GHOSTLINK READY\r\n");           // the PC looks for this
}

// Main loop: feed ring buffer bytes to the state machine, handle the frame timeout.
void gl_poll(void)
{
    uint8_t b;
    while (uart_read(&b)) {
        last_byte_ms = millis();
        on_byte(b);
    }
    // Mid-frame and silent for 200 ms: the rest was lost, drop it so the next frame is not
    // glued to it. The uint32 subtraction also works across the millis() wrap.
    if (rx_state != 0 && (uint32_t)(millis() - last_byte_ms) > GL_FRAME_TIMEOUT_MS) {
        stats[S_TIMEOUT]++;                    /* partial frame abandoned */
        rx_state = 0;
    }
}
