#include "nrf.h"
int main(void) { NRF_RADIO->SHORTS = RADIO_SHORTS_READY_START_Msk; NRF_RADIO->TASKS_TXEN = 1; NRF_RADIO->TASKS_RXEN = 1; for (;;); }
