#include "stm32g0xx.h"
int main(void) { DAC1->MCR = 2; DAC1->DHR12R1 = 1241; DAC1->CR |= DAC_CR_EN1; for (;;); }
