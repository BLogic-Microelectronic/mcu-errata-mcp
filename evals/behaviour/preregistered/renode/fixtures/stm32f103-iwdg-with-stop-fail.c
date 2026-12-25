#include "stm32f1xx.h"
int main(void) { IWDG->KR = 0x5555; IWDG->PR = 4; IWDG->RLR = 2500; IWDG->KR = 0xCCCC; for (;;) { __WFI(); IWDG->KR = 0xAAAA; } }
