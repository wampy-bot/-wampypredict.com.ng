"""Small football-data.co.uk files shared by the tests."""

NEW = (
    "Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,FTR,HTHG,HTAG,HTR,Referee,HxG,AxG,"
    "HS,AS,HST,AST,HF,AF,HC,AC,HY,AY,HR,AR,B365H,B365D,B365A\n"
    "E0,16/08/2026,12:30,Arsenal,Chelsea,2,1,H,1,0,H,M Oliver,1.85,0.92,15,8,6,3,10,13,7,4,1,2,0,0,1.9,3.6,4.2\n"
    "E0,01/11/2026,15:00,Everton,Fulham,0,0,D,0,0,D,A Taylor,0.71,0.64,9,11,2,4,12,9,5,6,2,1,0,1,2.6,3.2,2.8\n"
    ",,,,,,,,,,,,,,,,,,,,,,,,,,,,\n"
)
OLD = (
    "Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,FTR,HTHG,HTAG,HTR,Referee,"
    "HS,AS,HST,AST,HF,AF,HC,AC,HY,AY,HR,AR,BbAvH\n"
    "E0,11/08/17,Arsenal,Leicester,4,3,H,2,2,D,M Dean,27,6,10,3,9,12,9,4,0,1,0,0,1.49\n"
)

# Odds for the same matches as NEW (2019-20 onward column names, with closing odds).
NEW_ODDS = (
    "Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,AvgH,AvgD,AvgA,Avg>2.5,Avg<2.5,"
    "AvgCH,AvgCD,AvgCA,AvgC>2.5,AvgC<2.5\n"
    "E0,16/08/2026,12:30,Arsenal,Chelsea,2,1,1.90,3.60,4.20,1.80,2.05,1.85,3.70,4.40,1.75,2.10\n"
    "E0,01/11/2026,15:00,Everton,Fulham,0,0,2.60,,2.80,abc,1.0,2.55,3.20,2.85,,\n"
)
# Up to 2018-19 the averages are BetBrain columns and there are no closing odds.
OLD_ODDS = (
    "Div,Date,HomeTeam,AwayTeam,FTHG,FTAG,BbAvH,BbAvD,BbAvA,BbAv>2.5,BbAv<2.5\n"
    "E0,11/08/17,Arsenal,Leicester,4,3,1.49,4.35,7.10,1.62,2.33\n"
)
