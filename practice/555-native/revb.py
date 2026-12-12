"""555 Rev B placement in board mm. Keep USB, battery and switch positions fixed."""
import board

LOC = dict(board.LOC, C1=(11.5,17.2,0), C2=(11.5,10.8,0),
           C4=(18.7,8.95,180), C5=(20.45,16.3,0), C7=(34.85,15.95,180))
TEXT = dict(board.TEXT, C1=(14.1,18), C2=(11.5,9), C4=(18.7,7.5),
            C5=(20.45,18.1), C7=(34.85,17.5), U3=(36.85,9.95), C6=(37.85,8.5),
            R7=(32,17.5), R6=(33.3,4.95))
LEGENDS = board.LEGENDS[:5]+[['BANYU 555   REV B',22,2.5],['Li-ion 1S',6,9.05],
                             ['BREATH   2s',33,23.5]]
