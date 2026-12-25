#include "stm32f1xx.h"
int main(void) { FLASH->KEYR = 0x45670123; FLASH->KEYR = 0xCDEF89AB; FLASH->CR |= FLASH_CR_PER; FLASH->AR = 0x0800FC00; FLASH->CR |= FLASH_CR_STRT; __NOP(); while (FLASH->SR & FLASH_SR_BSY); FLASH->CR &= ~FLASH_CR_PER; for (;;); }
