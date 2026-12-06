import sys; sys.path.insert(0,'planning/image_tools')
from svgkit import Svg
O='docs/part-03-python/img/'
s=Svg(1500,560,'Anatomy of a test: arrange, act, assert')
s.box(40,100,760,230,['def test_classify_warn():','    temp = 85                       # arrange','    result = classify(temp)         # act','    assert result == "WARN"         # assert'],'grey',size=24,mono=True,anchor='start')
n=[('Arrange','set up the input','blue'),('Act','call the code under test','orange'),('Assert','say what must be true','green')]
for i,(a,b,c) in enumerate(n):
    s.box(860,100+i*80,580,66,[a+': '+b],c,size=24)
s.text(40,400,'If the assert is false, pytest shows the file, the line and both values.',size=26,bold=True)
s.text(40,450,'Name tests after behaviour: test_rejects_bad_line, not test1.',size=24)
s.text(40,495,'One test checks one idea. Small tests point straight at the bug.',size=24)
s.save(O+'py14-anatomy.svg')
s=Svg(1500,560,'Test the edges, not just the middle')
s.text(40,100,'classify(temp): WARN above 80, CRITICAL above 90',size=26,bold=True)
pts=[(40,'70','OK','green'),(310,'80','OK (not above 80)','green'),(580,'80.1','WARN','orange'),(850,'90','WARN (not above 90)','orange'),(1120,'90.1','CRITICAL','red')]
for x,a_,b_,c in pts:
    s.box(x,180,230,80,a_,c,size=30,mono=True);s.text(x+115,305,b_,size=22,anchor='middle')
s.text(40,420,'Bugs live at the boundary: > versus >=, empty list, zero, one item, missing key.',size=26,bold=True)
s.text(40,465,'Write a test for each edge, plus one bad input that must raise an error.',size=24)
s.save(O+'py14-edges.svg')
s=Svg(1500,520,'Fakes: test your logic without the network')
s.box(40,100,380,110,['get_temp(host)','real: calls the API'],'red',size=24,bold_first=True)
s.box(40,260,380,110,['fake_get_temp(host)','returns 91.0 at once'],'green',size=24,bold_first=True)
s.arrow(420,155,560,200);s.arrow(420,315,560,230)
s.box(560,150,420,100,['alert_if_hot(get_temp, host)','your logic'],'blue',size=24,bold_first=True)
s.text(1010,190,'Pass the function in as a',size=24);s.text(1010,225,'parameter. Tests pass a fake.',size=24)
s.text(40,440,'Code that takes its dependencies as arguments is easy to test.',size=26,bold=True)
s.save(O+'py14-fakes.svg')
