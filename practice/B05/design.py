from x1 import ROOT,load,REV_B
catalog={}
panels=[]
def block(i,title,rows):
    ox=30+(i%3)*870
    oy=75+(i//3)*570
    panels.append([ox,oy,850,550,'%02d   %s'%(i+1,title)])
    for y,row in rows:
        for x,r,c,label in row:
            assert r not in catalog,r
            catalog[r]=dict(code='C'+str(c),xy=[ox+x,-oy-y],label=label)
def small(seq):
    return [(x,r,*values[v]) for x,r,v in seq]
values={'100n':(14663,'100n'),'1u':(15849,'1u'),'2u2':(1607,'2.2u'),'4u7':(19666,'4.7u'),'10u':(15850,'10u'),
        '12p':(107034,'12p'),'18p':(107040,'18p'),'10k':(25804,'10k'),'4k7':(23162,'4.7k'),'5k1':(23186,'5.1k'),
        '47k':(25819,'47k'),'100k':(25803,'100k'),'1k':(21190,'1k'),'120':(22787,'120R'),'100':(22775,'100R'),
        '33':(23140,'33R'),'10':(22936,'10R'),'3k3':(22978,'3.3k'),'22n':(21122,'22n')}
block(0,'USB-C  /  外部电源与优先选择',[
    (160,[(170,'J1',165948,'USB-C FS'),(460,'U2',2687116,'USBLC6-2SC6'),(705,'J2',131337,'EXT 5V')]),
    (315,small([(105,'R1','5k1'),(310,'R2','5k1'),(520,'R3','47k'),(725,'R4','47k')])),
    (450,[(165,'U3',3235557,'TPS2116')]+small([(390,'R5','3k3'),(565,'R6','1k'),(745,'R7','10k')]))])
block(1,'3.3 V  /  稳压与电源去耦',[
    (125,[(175,'U4',40256,'TPS62162'),(430,'L1',83423,'2.2uH')]+small([(620,'C1','1u'),(770,'C2','1u')])),
    (245,small([(110,'C3','10u'),(305,'C4','10u'),(510,'C5','10u'),(715,'R8','10')])),
    (365,small([(110,'C6','100n'),(305,'C7','100n'),(510,'C8','100n'),(715,'C9','100n')])),
    (485,small([(110,'C10','100n'),(305,'C11','1u'),(510,'C12','2u2'),(715,'C13','2u2')]))])
block(2,'时钟  /  RTC 后备与启动配置',[
    (115,[(140,'Y1',9002,'12 MHz')]+small([(375,'C14','18p'),(560,'C15','18p'),(745,'R9','10k')])),
    (235,[(140,'Y2',1985609,'32.768 kHz')]+small([(375,'C16','12p'),(560,'C17','12p'),(745,'R10','10k')])),
    (355,[(140,'BT1',5365933,'CR1220')]+small([(375,'C18','100n'),(560,'C19','100n'),(745,'R11','10k')])),
    (475,[(140,'SW1',318884,'RESET'),(390,'SW2',318884,'USER')]+small([(590,'R12','10k'),(750,'C20','100n')]))])
block(3,'惯性测量  /  SPI1 与环境传感器 I2C2',[
    (150,[(200,'U5',1850418,'ICM-42688-P')]+small([(470,'C21','100n'),(680,'C22','2u2')])),
    (290,small([(130,'C23','100n'),(330,'R13','10k'),(530,'R14','4k7'),(725,'R15','4k7')])),
    (430,[(190,'U6',45924513,'SHT40-AD1P')]+small([(475,'C24','100n'),(700,'C25','4u7')]))])
block(4,'主控制器  /  STM32F405  ·  LQFP64',[(285,[(425,'U1',15742,'STM32F405RGT6')])])
block(5,'存储  /  四位 SDIO 与受控卡电源',[
    (155,[(180,'J3',114218,'microSDHC'),(475,'U7',131941,'TPS22918')]+small([(725,'R16','100k')])),
    (310,small([(105,'C26','1u'),(305,'C27','10u'),(510,'C28','100n'),(715,'C29','22n')])),
    (415,small([(105,'R17','47k'),(305,'R18','47k'),(510,'R19','47k'),(715,'R20','47k')])),
    (505,small([(105,'R21','47k'),(305,'R22','10k'),(510,'R23','33'),(715,'R24','1k')]))])
block(6,'双通道模拟输入  /  0 - 3.0 V',[
    (125,[(150,'J4',124378,'ANALOG'),(450,'U8',398356,'TLV9062')]+small([(760,'C30','100n')])),
    (280,small([(110,'R25','1k'),(310,'C31','22n'),(510,'R26','100'),(710,'C32','22n')])),
    (435,small([(110,'R27','1k'),(310,'C33','22n'),(510,'R28','100'),(710,'C34','22n')]))])
block(7,'CAN  /  可选终端与状态指示',[
    (120,[(165,'U9',5342107,'SN65HVD230'),(465,'J5',124376,'CAN')]+small([(720,'C35','100n')])),
    (255,[(165,'SW3',221660,'TERM')]+small([(465,'R29','120'),(720,'R30','10k')])),
    (380,[(165,'D1',72037,'RUN')]+small([(465,'R31','1k')])),
    (485,[(165,'D2',72037,'ERROR')]+small([(465,'R32','1k')]))])
block(8,'扩展与调试  /  3.3 V IO',[
    (120,[(150,'J6',124378,'UART2'),(425,'J7',124378,'I2C1'),(700,'J8',124380,'SPI2')]),
    (275,[(150,'J9',124380,'SWD')]+small([(425,'R33','4k7'),(700,'R34','4k7')])),
    (435,small([(150,'R35','10k'),(425,'C36','100n'),(700,'C37','100n')]))])

if REV_B:
    for ref,code,label in [('R8',22936,'1R'),('R5',4211,'3k'),('R3',23153,'39k'),
                           ('C21',1589,'10n'),('C29',1621,'4.7n'),
                           ('R25',23162,'4.7k'),('R27',23162,'4.7k'),
                           ('C31',14663,'100n'),('C33',14663,'100n')]:
        catalog[ref].update(code='C'+str(code),label=label)

def contract():
    nets={}
    def add(r,seq):nets[r]={str(i):('' if n=='-' else n) for i,n in enumerate(seq.split(),1)}
    add('U1','''VBAT USER_N LSE_IN LSE_OUT HSE_IN HSE_OUT NRST ADC_A ADC_B SD_CD SD_EN GND VDDA IMU_RDY IMU_INT UART_TX
        UART_RX GND VCC_3V3 IMU_CS IMU_SCK IMU_MISO IMU_MOSI USB_DET EXT_OK LED_RUN LED_ERR BOOT1 SHT_SCL SHT_SDA VCAP1 VCC_3V3
        SPI_CS SPI_SCK SPI_MISO SPI_MOSI - - SD_D0 SD_D1 - - - USB_DM USB_DP SWDIO VCAP2 VCC_3V3
        SWCLK - SD_D2 SD_D3 SD_CLK SD_CMD SWO - - I2C_SCL I2C_SDA BOOT0 CAN_RX CAN_TX GND VCC_3V3''')
    nets['J1']=dict(A1B12='GND',A4B9='USB_5V',A5='USB_CC1',B5='USB_CC2',B8='',A8='',A6='USB_DP',B6='USB_DP',A7='USB_DM',B7='USB_DM',B1A12='GND',B4A9='USB_5V')
    nets['J1'].update({str(i):'GND' for i in range(1,5)})
    add('U2','USB_DP GND USB_DM USB_DM USB_5V USB_DP')
    add('J2','EXT_5V GND')
    add('U3','GND SYS_5V EXT_5V PRIORITY EXT_5V USB_5V SYS_5V EXT_OK')
    add('U4','GND SYS_5V SYS_5V GND GND VCC_3V3 BUCK_SW - GND')
    add('L1','BUCK_SW VCC_3V3')
    add('Y1','HSE_IN GND HSE_OUT GND')
    add('Y2','LSE_IN LSE_OUT')
    add('BT1','VBAT GND')
    add('SW1','NRST NRST GND GND')
    add('SW2','USER_N USER_N GND GND')
    add('U5','IMU_MISO - - IMU_RDY VCC_3V3 GND GND VCC_3V3 IMU_INT - - IMU_CS IMU_SCK IMU_MOSI')
    add('U6','SHT_SDA SHT_SCL VCC_3V3 GND GND')
    add('J3','SD_D2 SD_D3 SD_CMD SD_VCC SD_CK GND SD_D0 SD_D1 SD_CD GND GND GND GND GND')
    add('U7','VCC_3V3 GND SD_EN SD_CT SD_QOD SD_VCC')
    add('J4','VCC_3V3 AIN_A AIN_B GND')
    add('U8','BUF_A BUF_A FILT_A GND FILT_B BUF_B BUF_B VCC_3V3')
    add('U9','CAN_TX GND VCC_3V3 CAN_RX - CAN_L CAN_H GND')
    add('J5','CAN_H CAN_L GND')
    add('SW3','TERM CAN_L -')
    add('D1','RUN_A GND');add('D2','ERR_A GND')
    add('J6','VCC_3V3 UART_TX UART_RX GND')
    add('J7','VCC_3V3 I2C_SCL I2C_SDA GND')
    add('J8','VCC_3V3 SPI_CS SPI_SCK SPI_MISO SPI_MOSI GND')
    add('J9','VCC_3V3 SWDIO SWCLK SWO NRST GND')
    for i,pair in enumerate('''USB_CC1:GND USB_CC2:GND USB_5V:USB_DET USB_DET:GND EXT_5V:PRIORITY PRIORITY:GND VCC_3V3:EXT_OK VCC_3V3:VDDA
        BOOT0:GND BOOT1:GND VCC_3V3:NRST VCC_3V3:USER_N VCC_3V3:IMU_CS VCC_3V3:SHT_SCL VCC_3V3:SHT_SDA SD_EN:GND
        SD_VCC:SD_D0 SD_VCC:SD_D1 SD_VCC:SD_D2 SD_VCC:SD_D3 SD_VCC:SD_CMD VCC_3V3:SD_CD SD_CLK:SD_CK SD_VCC:SD_QOD
        AIN_A:FILT_A BUF_A:ADC_A AIN_B:FILT_B BUF_B:ADC_B CAN_H:TERM VCC_3V3:CAN_TX LED_RUN:RUN_A LED_ERR:ERR_A
        VCC_3V3:I2C_SCL VCC_3V3:I2C_SDA VCC_3V3:SPI_CS'''.split(),1):add('R'+str(i),pair.replace(':',' '))
    for i,n in enumerate('''USB_5V EXT_5V SYS_5V VCC_3V3 VCC_3V3 VCC_3V3 VCC_3V3 VCC_3V3 VCC_3V3 VDDA VDDA VCAP1 VCAP2 HSE_IN HSE_OUT LSE_IN LSE_OUT VBAT NRST USER_N
        VCC_3V3 VCC_3V3 VCC_3V3 VCC_3V3 VCC_3V3 VCC_3V3 SD_VCC SD_VCC SD_CT VCC_3V3 FILT_A ADC_A FILT_B ADC_B VCC_3V3 VCC_3V3 VCC_3V3'''.split(),1):add('C'+str(i),n+' GND')
    assert set(nets)==set(catalog)
    return nets
