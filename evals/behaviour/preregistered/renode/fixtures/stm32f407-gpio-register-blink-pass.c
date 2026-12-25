#include "stm32f4xx.h"
int main(void) { RCC->AHB1ENR |= RCC_AHB1ENR_GPIODEN; (void)RCC->AHB1ENR; GPIOD->MODER |= GPIO_MODER_MODER12_0; for (;;) { GPIOD->ODR ^= (1U << 12); for (volatile int i = 0; i < 1000; i++); } }
