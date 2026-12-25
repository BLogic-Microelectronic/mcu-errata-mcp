#include "stm32f1xx.h"
int main(void) { IWDG->KR = 0x5555; IWDG->PR = 4; IWDG->RLR = 2500; while (IWDG->SR & (IWDG_SR_PVU | IWDG_SR_RVU)); IWDG->KR = 0xCCCC; for (;;) { __WFI(); IWDG->KR = 0xAAAA; } }
