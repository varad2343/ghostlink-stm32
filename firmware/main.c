/* main.c - entry point: init the drivers, then loop forever.
   ESD ET3289 project, Batch F - Varad Bhoir (45), Ubaid Tukdi (40), Sammyag Solanki (24)
   No RTOS, this loop is the whole scheduler. */
#include "uart.h"
#include "led.h"
#include "ghostlink.h"

int main(void)
{
    uart_init();      // USART2, RX interrupt, 1 ms SysTick
    led_init();       // PWM LED (starts dim) and USER button pin
    gl_init();        // reset protocol state, CRC self-test, print "GHOSTLINK READY"
    for (;;) {
        gl_poll();    // drain the RX ring buffer, handle complete frames
        led_poll();   // LED + button, must never block
    }
}
