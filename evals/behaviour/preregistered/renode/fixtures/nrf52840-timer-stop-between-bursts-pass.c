#include "nrf.h"
int main(void) { NRF_TIMER1->TASKS_START = 1; NRF_TIMER1->TASKS_STOP = 1; NRF_TIMER1->TASKS_SHUTDOWN = 1; for (;;) __WFE(); }
