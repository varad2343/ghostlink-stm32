/* led.c - status LED on LD4 (PA5), TIM2 channel 1 PWM.
   ESD ET3289 project, Batch F - Varad Bhoir (45), Ubaid Tukdi (40), Sammyag Solanki (24)

   The LED never blinks on its own, so every blink means something:
     IDLE      dim glow (4 % PWM)        board running (waiting or receiving)
     FILE DONE one long flash (1 s)      whole announced file received
     ERROR     counted short blinks      1 = CRC error      2 = wrong sequence
                                         3 = file too big   4 = bad read range
                                         5 = unknown message type
   Codes are queued and played one after another, each with a dark gap before and
   after, so two events close together are still shown separately.
   Blue USER button (B1, PC13): press to replay the last code.
   led_poll() is a small state machine on millis(), it never waits. */
#include "led.h"
#include "board.h"
#include "uart.h"

// TIM2 clock = 16 MHz / (PSC + 1) = 1 MHz, counts 0..ARR = 1000 steps -> 1 kHz PWM
#define PWM_TOP         999u        /* 16 MHz / 16 / 1000 = 1 kHz PWM */
// duty = CCR1 / 1000
#define DIM_LEVEL       40u         /* 4 % duty: visible but clearly not "on" */
#define GAP_MS          400u        /* dark gap before and after every code */
#define BLINK_MS        250u        /* error blink: 250 ms on, 250 ms off */
#define LONG_MS         1000u       /* file-done flash */
#define CODE_DONE       0u          // errors use 1..5
#define QUEUE_SIZE      8u          // 7 usable (one slot empty, like the UART ring)

static uint8_t  queue[QUEUE_SIZE];
static uint8_t  q_head, q_tail;     /* only used from the main loop, no locking needed */
static uint8_t  playing, code;
static uint32_t code_start;         // millis() when the current code started
static uint8_t  last_code, have_last;   /* for the USER-button replay */
static uint8_t  btn_down;           // debounced state, 1 = pressed
static uint32_t btn_change_ms;      // time of the last accepted change

static void push(uint8_t c)
{
    uint8_t next = (uint8_t)((q_head + 1u) % QUEUE_SIZE);
    if (next == q_tail) return;      /* queue full: drop the newest code */
    queue[q_head] = c;
    q_head = next;
}

void led_init(void)
{
    RCC_IOPENR  |= 1u << 0;          /* GPIOA */
    RCC_APBENR1 |= 1u << 0;          /* TIM2 */

    // PA5: MODER bits 11:10 = 10 (AF), AFRL bits 23:20 = 2 (TIM2_CH1)
    GPIOA_MODER = (GPIOA_MODER & ~(3u << 10)) | (2u << 10);    /* PA5 alternate function */
    GPIOA_AFRL  = (GPIOA_AFRL & ~(0xFu << 20)) | (2u << 20);   /* AF2 = TIM2_CH1 */

    TIM2_PSC   = 15u;                     // 16 MHz / 16 = 1 MHz
    TIM2_ARR   = PWM_TOP;                 // 1 kHz
    TIM2_CCR1  = DIM_LEVEL;
    // OC1M = 110 (PWM mode 1), OC1PE = preload so a new CCR1 applies at the next period (no glitch)
    TIM2_CCMR1 = (6u << 4) | (1u << 3);   /* PWM mode 1, preload */
    TIM2_CCER  = 1u << 0;                 /* CH1 output on */   // CC1E
    TIM2_EGR   = 1u << 0;                 /* load PSC/ARR */    // UG
    TIM2_CR1   = (1u << 7) | (1u << 0);   /* auto-reload preload, counter on */   // ARPE | CEN

    RCC_IOPENR  |= 1u << 2;          /* GPIOC */
    // PC13: MODER bits 27:26 = 00 (input)
    GPIOC_MODER &= ~(3u << 26);      /* PC13 input (reset state is analog) */
}

// remember the code for the button replay, then queue it
static void remember(uint8_t c) { last_code = c; have_last = 1; push(c); }

// Only LED_DONE exists: whole file received -> one long flash.
void led_event(led_event_t e)
{
    if (e == LED_DONE) remember(CODE_DONE);
}

// Called for every NACK sent. Wire codes (1, 4, 6, 7, 8) are not consecutive,
// so map them to a blink count 1..5.
void led_error(uint8_t nack_reason)
{
    switch (nack_reason) {
    case 1:  remember(1); break;         /* CRC mismatch */
    case 6:  remember(2); break;         /* unexpected sequence number */
    case 7:  remember(3); break;         /* too big */
    case 8:  remember(4); break;         /* bad range */
    default: remember(5); break;         /* unknown message type */
    }
}

// Called from the main loop. Only looks at the clock and sets the LED for "now".
void led_poll(void)
{
    uint32_t now = millis();

    /* USER button: act once per press, ignore contact bounce for 50 ms */
    // pressed = PC13 low
    uint8_t down = !(GPIOC_IDR & (1u << 13));
    if (down != btn_down && now - btn_change_ms > 50u) {
        btn_down = down;
        btn_change_ms = now;
        // replay on press only, and only if nothing is playing or queued, so replays do not pile up
        if (down && have_last && !playing && q_tail == q_head) push(last_code);
    }

    // start the next queued code
    if (!playing && q_tail != q_head) {
        code = queue[q_tail];
        q_tail = (uint8_t)((q_tail + 1u) % QUEUE_SIZE);
        code_start = now;
        playing = 1;
    }

    // timeline: [dark gap 400 ms] [blinks or long flash] [dark gap 400 ms]
    if (playing) {
        uint32_t t = now - code_start;
        // lit part: done = 1 s flash, error code N = N blinks of (250 on + 250 off)
        uint32_t lit = (code == CODE_DONE) ? LONG_MS : code * 2u * BLINK_MS;
        if (t < GAP_MS) {
            TIM2_CCR1 = 0;                                   /* dark gap before */
        } else if (t < GAP_MS + lit) {
            uint32_t u = t - GAP_MS;
            // done: always on. error: on for the first 250 ms of every 500 ms
            int on = (code == CODE_DONE) || (u % (2u * BLINK_MS)) < BLINK_MS;
            TIM2_CCR1 = on ? PWM_TOP : 0;
        } else if (t < GAP_MS + lit + GAP_MS) {
            TIM2_CCR1 = 0;                                   /* dark gap after */
        } else {
            playing = 0;
        }
        if (playing) return;
    }

    TIM2_CCR1 = DIM_LEVEL;                                   /* idle */
}
