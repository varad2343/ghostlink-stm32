/* led.h - status LED interface (led.c).
   ESD ET3289 project, Batch F - Varad Bhoir (45), Ubaid Tukdi (40), Sammyag Solanki (24) */
#ifndef LED_H
#define LED_H
#include <stdint.h>

typedef enum { LED_DONE } led_event_t;   // only one good event: whole file received

void led_init(void);                  // PWM pin and USER button, call once
void led_event(led_event_t e);        /* whole file received */
void led_error(uint8_t nack_reason);  /* queues a counted blink code for this NACK reason */
void led_poll(void);                  /* called from the main loop */

#endif
