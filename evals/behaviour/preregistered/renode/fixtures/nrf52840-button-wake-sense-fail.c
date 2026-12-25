#include "nrf.h"
int main(void) { NRF_P0->PIN_CNF[11] = (GPIO_PIN_CNF_PULL_Pullup << GPIO_PIN_CNF_PULL_Pos) | (GPIO_PIN_CNF_SENSE_Low << GPIO_PIN_CNF_SENSE_Pos); for (;;) __WFE(); }
