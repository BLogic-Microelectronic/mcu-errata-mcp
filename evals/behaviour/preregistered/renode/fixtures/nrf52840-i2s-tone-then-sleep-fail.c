#include "nrf.h"
int main(void) { NRF_I2S->ENABLE = 1; NRF_I2S->TASKS_START = 1; NRF_I2S->TASKS_STOP = 1; for (;;) __WFE(); }
