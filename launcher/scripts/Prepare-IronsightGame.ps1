# SPDX-License-Identifier: AGPL-3.0-only
# Prepares the game for this launcher: Prepare-Base.ps1 does what the game needs to start (rights, the EOS library, settings,
# firewall), then come this launcher's own changes to the game's archives and its program. The installer calls it.
# Exit 0 done, 1 error, 3 administrator rights needed (only with -NoAdmin). ResultPath: that word, then the reason.
[CmdletBinding()]
param(
  [Parameter(Mandatory = $true)][string]$PackageRoot,
  [Parameter(Mandatory = $true)][string]$GameRoot,
  [Parameter(Mandatory = $true)][string]$ResultPath,
  [switch]$NoAdmin
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

function Write-Result {
  param([string]$Word, [string]$Reason = '')
  $lines = @($Word) + @($Reason | Where-Object { $_ })
  [IO.File]::WriteAllText($ResultPath, (($lines -join "`r`n") + "`r`n"), (New-Object Text.UTF8Encoding $false))
}

trap {
  $reason = $_.Exception.Message
  $rights = $reason.StartsWith('NEEDS-ADMIN: ')
  if ($rights) { $reason = $reason.Substring(13) }
  # Windows refused a file or a rule: with an administrator's rights it may work
  for ($cause = $_.Exception; $NoAdmin -and $cause; $cause = $cause.InnerException) { if ($cause -is [UnauthorizedAccessException]) { $rights = $true } }
  try { Write-Result $(if ($rights) { 'NEEDS-ADMIN' } else { 'ERROR' }) $reason } catch { }
  if ($rights) {
    Write-Host "Administrator rights needed: $reason"
    exit 3
  }
  [Console]::Error.WriteLine($reason)
  exit 1
}

$expectedExeHash = (
  'BCB600328A1AAC579913C9E1878EFED2CF3C5ADD541AA9DDFA0EF696B5E23A1B'
)
$expectedPatchedExeHash = (
  'DC917F800DB182329792B7FAD3D9FECCE6820FD210E2E681F0AE4F6E2935E3B3'
)
$priorPatchedExeHashes = @(
  '119A1D923D5CF482F28CFA1C51C71E95D10931778C028979AEAF8B3730F3E0C3',
  '7F0A0851E7D750F65B836C0F703002FD4311432891FD71C6D4935C3C579E52C2',
  'CDC4CD408CE328EFB02CEC326B87230EAD1C6C6DBC139E5CA4A0CC82E9301252',
  '97B33FCE973889F9D3708C3CCD40E807CD30EB304D6A7D072F19AEC91749E77B',
  '64CEFDDF28ADE8D69843D0651F0719AEBAB892BE42E9DFE424B9759A6A041B1C',
  'A6E219A1A2321BF29573998E43BCBAE794B38EDB55A3B95C024CE94A46D702D4',
  '84974D2E0DE4E39821D4EF78D1C9E7201349760B4719AAEFB1D31ED1C5F525B6',
  '64975AF273E002D200517C045DAE12756D6CEC35EF93E965F6FF2F4DB5D5BA6D',
  'ED6424900AA5DEC7B39C039040C0BA7040DA1461E3292F20873A8B027C1C52C2',
  'F24E26E4EFCB4E484D3543C728E722759CBB9C99CDE21D0885DD85CF7AF1720E',
  '0E571D7CEB3F75F8F081CDA7136FC57D115B08F2361BA5C193970A6E58615FE4',
  'F822A33E3D3BFFE9A15986965A89E8B0F5D979EBC26D815262F97D067D4BD316',
  '4E1694F2F8B69C0B956255FFE45C241BB21C2FA0764B435C7777AC8A8853A5FA',
  '697FD313106673FF863C6795199B0C6EC1285CCB0C4B006FE19115A7449367E3',
  '1C4B5AEAB60F86FB2589067493C399F47CAD5E7F00F61570B92DB775D0A01F1C',
  '5610DF65E5C27A11143A882F96C0541967494B596688718D343AF47E8CC6B704',
  'C3F9BD3A9757F2B4BE4282FABE7A5FEE2155EC936B0320F6D08E46D25401CBAD',
  '2A275C5BEE2EE933429DDC0F83853F9F6E9BACD12C24E0A1A84D62C151582437',
  '763810768E4F2E444F477D86636748BA74EA570A85358F86A875CDE50C30D85F',
  'D94CD1479940D6490A84E9D5EA0492F2194F7761A0FFDA2641040E6F31CDBC9C',
  '60C4A0EEF9BBB75C64CDED33B28E9E091D2EE20081E104FFE6A6CEBAAF927B08',
  'ADA46612E624E415CC959F37A9FC1F0C31B4BBD31BED88463848631A2F7534F7',
  '92DC892B7B8312E22C4C4A875F8647795C476E470C8599688548ED6BF6B66B2E',
  'DDCAB8520B1599FCD9C89364537FB06EF3899A5B08945254761358CAECD13255',
  'C8F7ADA4CE32DE4ED438BE0B15DA97999B381439600E730556E65E332919DBCE',
  'A6D20A15D9152A15FB54E62B95820BD60477F08E8227DF42271F358720448A5C',
  '9F0A5A6442187DDB4F70E51640961121593CDD62CDB44C0BDDC6C430E20117CF',
  '56415C67B930B0623D38A935BCA6924D464877B3B0D84381B6BEB58A5E7206B7',
  'C6A70709215E164C4950C562D5E8F81D13463179C2E27EDFD432C0F05BFDA905',
  'F161FCE2B8A8169CCF8294213CA294AAB1E3D56BCB3CB4DF6E2D451A8CBA2D56',
  'E854B18DC7378ADA098295DE0ED631F9A082F48B1E583DF05F7FEB075F4AAAD4',
  'A40C65F1CD2C97EB4B58A5E0586AC0226AFCE1E940276B998FA2957524D817E6',
  'AC9285F8501FF4ABE843B84275A324AFCE0ECA53B850ED5A61D197BD6D891313',
  '41E92104EA824BD2047EADDDFFDC16645298D0280D423712EE8B51B650F85B65',
  '8BBB8BFEB9926E640F2232328210A889D2804BF3A8AC5FEC1239C82A7D394248',
  '627F524BF2A176E6B941A44741F40D679CAB0FF261B2B14303B67FC20C827FBB',
  '203B77F60EF10FE21CB99A1B484D51455364ABFAD1A89EE6A130D250DA1B0350'
)
$expectedProxyHash = (
  'EF6F5E946FAA0CC633EAE963D15924908B9300F16D320A2A761CED32084B25E1'
)
$priorReviewedProxyHashes = @(
  'D5625A004EEF1BA5C8C4C7F7F14089FE5C6208544CDCB542AE1315D11DD06C23',
  'CE46186D394A5A0F27A6260BAC42BE186479C7160A4545A1838CD49A98F21C69',
  '6DDD2C9772D285204E2F3E8673B3B6299AB2708CCCEEF5D62453E5D4D3A7D763',
  'CEA5E853CA522E8DD39334E5E10BB1CB489D7F25CEA44039FAC2834B63A4164C',
  '1158C048D8478AC43847817F3FC9D9CB09E0E460ADE4B2692ED5AE0E9EEE730F',
  '143CFC70C50A2146F5BA3648C93878BE61C09847B505F4CADC3845BB00250EF8',
  'BC68A90CDBABDB5D64C9A16344C8862FD2F29018943E8E11D937C8F8F5E6F675',
  '37204F778094BEC0448C08D050A56AE312F37A1A76EA55D31C5C94F4C5BC3D49',
  'AF9CB5DD08ACACADB8A0D6637D256488B1B32BB66A47DF93A584E58CAD8C4BC9',
  '8CFF256CAF48B266A39E539B92338BD3D5619EF8908C794230A18D03C553B418',
  '5A7AB34BCB8B1907B9E0CD0C0D37CDDA20DE8BADEF0206A656B8E9F97945E01D',
  '8F0B0A6A8E276EE999566937706E1169C5A2C70555D2B3A684A8C95EE565FBAF',
  '21D6806F73C79C3C751189940C9EE6695CC9D597223151E3AE78501076B347DE',
  '6E2FD50993A0B45591D1FAB6A8316C96A28FBF4F126FDD53DCD2E6D6ABC4D6A1',
  '9A5CC00C228547E9D020A0BB9B7E6C2E3B1243A97035295354A1325018DD8BE9',
  '5C9DE9DE9D21068EC86D74385EC452FB9F165E99B48EB0B36857EDC570739220',
  '8F9F337BC5667BBBFE9C6176BF7173CF505DF5D492F15E2BD1898604AB1006A3',
  '85D3A59162EED140CFB93D4714A9B30C1320F6506A8B296BFEC876CAF8CBDA69',
  'CB62156FCD05040A17E5A7E9A86BA23C1E0B44A3F0BAD474E201FCCB3C19A3FA',
  '133AA1FBF2CEAE6E6F9E44CA78AB2FA9B91448C3E345C2AC3252FDA34075C769',
  'F4BAE3BFF089ACDE444C49B046157674F3BC6342008D8E7F0F886C7AB31E23F2',
  'AAF3B47D3478346398859DE297146C5D53F96BCF37235312E0DC4EF683B538BA',
  'FF7EB74FFA883206F3531F821E88B9D6D5B8CBB4776ED785816E08DA86C140D6',
  '5552FD9E3E48EBABD13A5708654097A0E2FC465C27C9E3CFC00694D16834EB6B',
  'A6C2735D0605C395B1E2491C2788E534C03C7C4FEF131417E418A7972E25F1F8',
  'DFF9FD8A584C30EEFB3F08F4EC0AA977D76BF396C6DF9CDC7971A54616FE314A',
  'BF5C19D89BB84FFED54E49C64A2F79FA51A8F4D4B4CEBCEF8E3EB7FFA631C291',
  '57835AD1E1FB9ED986545692CAC9196911FE4B4B959C7BBA88BF3EAFF389DA62',
  'F0A0698D616B9455CFECB4869FF2C5FE7220D533E9AA683660976C15CE942134',
  'F3E9D1DC5BCEFCFCA63932526E760F9503F26465F34E5C8A34FED0D0582C7275',
  'E52D699D2DE5C099077C13082A3F2B500DEE5DD874761143F09C0F8E3027DFE9',
  '3623A1B03CEB0FFF10917DBEB73484B255B95EB7204DF727BA82E92AC09020CC',
  'B86E780A1E6F0EB85C7E986E2917FB462416855F940019295B86B2F1DD6A6F64',
  'ABE56E90AAA826E40B4F952D365550CBEDAA8D4BD803DF17402D789F9A42EF0F',
  '2068684BCD79B5FAA954544D847D7C9181C7E5C693D97BFF87DE08286A0FF9DF',
  'D72D83AC0CFA9A2AD52D586819AEBF7CB49A45028181B8562181F947517B1639',
  'C318316671D59BA9432A6EC3A35360D79D672A17BF4216F05F0322DDD035B852',
  '2F98327C5DAB88C7B30D0791F4C2E307B5759B4A436CC0480DA2B2BB3CDDC325',
  'D15C6927721A6F51FDFC4532A088E54617A065EE43EBC1A5592682A7D7002F6E',
  '8FD511CD20648BE0386274829575575D89CA945F94D761290812618C78CBFD04',
  '05457CC463176FB3CA10BEC200D3A96037134CABA5AB2A3244666659B711E32A',
  'A65682AA7074D671F55FC057FC59DBA6CC91F6660BF85EE60669B3457C3D8830'
)

. (Join-Path $PSScriptRoot 'Prepare-Base.ps1') -PackageRoot $PackageRoot -GameRoot $GameRoot -ResultPath $ResultPath -NoAdmin:$NoAdmin

# The game may have been prepared by another launcher of this project, or by another version of this one. Everything they
# kept a copy of, and that this launcher has no version for, is the game's own again. Never fatal.
if ($labExeHash -cne $expectedPatchedExeHash) {
  try {
    $othersOutput = & (Join-Path $packageRoot 'runtime\python.exe') -I -B (Join-Path $packageRoot 'src\wpg_patch.py') `
      (Join-Path $labRoot 'data') '--restore-others' $PSCommandPath 2>&1
    foreach ($othersLine in $othersOutput) { Write-Host "Other launcher's changes: $othersLine" }
  }
  catch {
    Write-Host "Another launcher's changes were not checked: $($_.Exception.Message)"
  }
}

# In the Tutorial, Esc showed an empty menu, because the game asks its screen for something the screen doesn't have. The
# screen with that added goes into data\ui.wpg; the game's own is kept beside it (.orig-...). Never fatal.
$expectedTutorialMenuMovie = (
  '745F2E516FE39ABF3DBCB5D48825E8F8EF0E02737C3C01329AE1F6DE5F002642'
)
$expectedTutorialMenuSlot = (
  '26352FA3A6CB7756C6B7F766E0CD09CADBECDF5D90C6C4027507EC116F0D5664'
)
$gameTutorialMenuEntry = (
  '91443ED017482DF19901D36C17DA4B9E3A4965F0AA12C016B41D640992E1B188'
)
try {
  $tutorialMenuMovie = Join-Path $packageRoot 'client\game_menu_view_tutfix.gfx'
  $tutorialMenuSlot = Join-Path $packageRoot 'client\game_menu_view.slot'
  $uiArchive = Join-Path $labRoot 'data\ui.wpg'
  $pythonExe = Join-Path $packageRoot 'runtime\python.exe'
  $wpgPatch = Join-Path $packageRoot 'src\wpg_patch.py'
  Assert-Hash `
    -Path $tutorialMenuMovie `
    -Expected $expectedTutorialMenuMovie `
    -Description 'The packaged Tutorial menu movie'
  Assert-Hash `
    -Path $tutorialMenuSlot `
    -Expected $expectedTutorialMenuSlot `
    -Description 'The packaged Tutorial menu slot'
  if (Test-Path -LiteralPath $uiArchive -PathType Leaf) {
    $tutorialMenuOutput = & $pythonExe -I -B $wpgPatch $uiArchive 'ui\game_menu_view.gfx' '--slot' $tutorialMenuSlot $gameTutorialMenuEntry 2>&1
    if ($LASTEXITCODE -ne 0) {
      throw ($tutorialMenuOutput | Out-String)
    }
    Write-Host "Tutorial menu fix: $tutorialMenuOutput"
  }
}
catch {
  Write-Host "The Tutorial menu fix was not applied: $($_.Exception.Message)"
}

# The game's tables, texts and screens this launcher has its own version of, ready-made (client\*.slot). Archive and Entry:
# where it goes. Expected: our file's SHA-256. Game: the SHA-256 of the game's own, the only thing it may replace, but for
# the versions of earlier launchers in $knownSlots. wpg_patch.py keeps the game's own beside the archive.
$gameSlots = @(
  @{
    Archive = 'data\script.wpg'
    Entry = 'script\operation_info.xml'
    Slot = 'client\operation_info.slot'
    Expected = '25886D10437E60567FAE55DA054D91E70355CF7E6CA5F74DAD2E47A2C75657BF'
    Game = '4C87EC571F567BB71F5CD213B82A97B4757AB846EFEDDF9CBC7102827B641868'
    Description = 'The packaged Original fixes: a2 every Battle Pass runs now, each to the end of its days in the servers rotation (passes 1-3 on, 15 CHIP a tier)'
  },
  @{
    Archive = 'data\script.wpg'
    Entry = 'script\shop_info.xml'
    Slot = 'client\shop_info.slot'
    Expected = 'F64D55DA34E07D7255BD958B722FD63503975B77DE4710F247ED9D00B5EE96B9'
    Game = '5580C67201DCDDC06FB07999D84BA62CBEEC69BC51F328095AE3749A6976AE36'
    Description = 'The packaged Original fixes: a2: goods with a real-money (WP) price off the store'
  },
  @{
    Archive = 'data\script.wpg'
    Entry = 'script\operation_step_reward_info.xml'
    Slot = 'client\operation_steps.slot'
    Expected = 'F24321D7E31FC3FFA6FDA299D2701C2C439F1FAC2E14E8D97F6BF2BB4D869B81'
    Game = '3FC5C0597A59C37CBAEF6C953AC27638CFE948AD723A6296553C8BD593DD0007'
    Description = 'The packaged Original fixes: a2 the tiers of passes 1-3 (2019-2020), which the games last version lacks and the server runs first'
  },
  @{
    Archive = 'data\ui.wpg'
    Entry = 'ui\main_menu_view.gfx'
    Slot = 'client\main_menu_view.slot'
    Expected = '4C484272F26C1F098B5DEBFA78E7C48149C0235576885499F2DCBF20D840532E'
    Game = '935BAAD7625B5D9C7FD4815FE54F132E382C71C8AF6C942C6DFF3F99E7FDDD59'
    Description = 'The packaged Original fixes: a2 no W Coin counter and Charge button'
  },
  @{
    Archive = 'data\ui.wpg'
    Entry = 'ui\components.gfx'
    Slot = 'client\components.slot'
    Expected = 'E12BE6E6503F68E02AF68AE3B56C1ECC645D688419175E87616A3E8C0002B924'
    Game = '0A5A0D6CCA298D99F4E31BD2693055528161074C79475377472F15A4E126A675'
    Description = 'The packaged lobby top bar (shared library)'
  },
  @{
    Archive = 'data\script.wpg'
    Entry = 'script\item_list.xml'
    Slot = 'client\item_list.slot'
    Expected = 'E3CF9ABCBC2363AFF09310409CC5C92CE1E191C0F5187607CB515FEA78EB7972'
    Game = '5941158F1954E34A030D383BF497E45CC57AE4C794F40C0BDBF21EF9F9EFED9E'
    Description = 'The packaged Original fixes: a1 the titles of Battle Passes 1-3 ("Award given to those who..." showed)'
  },
  @{
    Archive = 'data\script.wpg'
    Entry = 'script\item_collect_info.xml'
    Slot = 'client\item_collect_info.slot'
    Expected = '09034AE901E7F86A92E182936EDFE3DC0186D5AB9D3B10ED759568C4FDA19D72'
    Game = '42845AB89C7533F90DEDF26C77761FB328BDA519617650E77CA3CE0197FF6E44'
    Description = 'The packaged Collection conditions'
  },
  @{
    Archive = 'data\script.wpg'
    Entry = 'script\localization_eng.xml'
    Slot = 'client\localization_eng.slot'
    Expected = 'B4AE407CC6F422910BCBF852D2E92E74831A3E5FC7D32690B28BC34EAA1B9F75'
    Game = '44743312F2E65E705198778048F71653C2880B484FF4799B17ACD6ECD9255EB4'
    Description = 'The packaged Original fixes: a2 two sentences that sent the player to the W Coin page, which is gone'
  },
  @{
    Archive = 'data\ui.wpg'
    Entry = 'ui\lobby_start_view.gfx'
    Slot = 'client\lobby_start_view.slot'
    Expected = 'CEA4F54DC74EEF1E80D57D365DC1D7BD03308C780F3383FC76E5F9CEEF0F3E04'
    Game = 'C1C5E56D972D5524A04F24FA72CFE50314ED8015B6A4DEBB4457FD0D69978CDE'
    Description = 'The packaged Original fixes: a2 the Battle Pass button shows the pass that runs, and not always the last one'
  },
  @{
    Archive = 'data\ui.wpg'
    Entry = 'ui\record_challenge_view.gfx'
    Slot = 'client\record_challenge_view.slot'
    Expected = '87667ACFA3DCF0A5D52732AC3F9DE8A20E997A8F67B43D2811D3111D00DE1961'
    Game = '284FAE26ED07924A6AA770DC31F57AC96616D352D10DB4702236D4B13A32E655'
    Description = 'The packaged Achievements tabs'
  },
  @{
    Archive = 'data\script.wpg'
    Entry = 'script\mode\gamemode_info.xml'
    Slot = 'client\gamemode_info.slot'
    Expected = '1A5A96B4CED76071B4CD6A7CF5A88DDE8943966E3462EFB49758F27D7008BF86'
    Game = '093365496574F9E899CF530D1DF3E02E4DB4626D98FFFE8BB6FB157DCB954F40'
    Description = 'The packaged Original fixes: a2 the maps of Ranked and Clan Match: without them picking either card closes the game'
  },
  @{
    Archive = 'data\ui.wpg'
    Entry = 'ui\store_main_view.gfx'
    Slot = 'client\store_main_view.slot'
    Expected = '3E5CFB8633F024641F0F91185948BE3B06933F73972582361478E0AC4C805633'
    Game = '8F2D062F4DC6B2A680E74041170C237C6896D3940232A55566AE369ADF4AF17E'
    Description = 'The packaged Original fixes: the W Coin Store tile is gone'
  },
  @{
    Archive = 'data\ui.wpg'
    Entry = 'ui\store_list_view.gfx'
    Slot = 'client\store_list_view.slot'
    Expected = '4E835AE8D561A70C147F44845793F5A8A4AFB78069E7406A9C4AF1BCAD0500BB'
    Game = '747439A89694D912097AD41F6828C299582E9306482E1C2CFC6D70250B3AE47E'
    Description = 'The packaged Original fixes: the W Coin Store page is gone, GP packs are in the CHIP Store'
  },
  @{
    Archive = 'data\ui.wpg'
    Entry = 'ui\operation_view.gfx'
    Slot = 'client\operation_view.slot'
    Expected = '99D42B7493EA6495E6CFE973D01364F9819626720B55846F26670167EB9886AC'
    Game = '6B02A94AB8BD495471097191D1D6F83EB108BC4E11235A4D62F5F3799F0F4326'
    Description = 'The packaged Original fixes: no BUY BATTLE PASS button for W Coin'
  }
)
$pythonExe = Join-Path $packageRoot 'runtime\python.exe'
$wpgPatch = Join-Path $packageRoot 'src\wpg_patch.py'
$knownSlots = @{
  'data\script.wpg|script\operation_info.xml' = @(
    'A13D1467B89400E0937365BBCCBD9606D60E16EE94E8422C2AC1B445D64D8B48',
    'AE8B1465549B243F5B86AA1F1F0DEF29F4A79655828E98D12D7696D28ADEF7E8'
  )
  'data\script.wpg|script\shop_info.xml' = @(
    '06D83B3C842396ADD685B9603C67300B735C62E6F97A2B7D4A80B6459905CABF',
    '0A8E89B281CD9FF33BC372BF2E4B59A359BD12FD2D5ADB4D99079D48569090AE',
    '167B56EF1B41AC614900D7EB18E17A243B9BACE5BB169E1DD1162539A9128624',
    '1689BDD754AF848A18D744AB5989CED9386444BF9BE590E1D9BF2CCB66DEF1BB',
    '1F0A1F95F30F1C0E62C5998507BC40459D74B74321B84E85A2865CB71A79AA05',
    '23E98D3751917ACBE085F9E1248DBE1507617A1E66BB2F259E22459317160618',
    '2649E8CECDC3235BF61CF0E2E239DE445E150AE742BFE74A943701319F6DBC90',
    '2EEF91F89119094AB42A2502E8A9D7C058C694225A04F64A0469B54F505FF08F',
    '2F047415B342C8AF998C26A63D62815E0AD6588DB7A31227BCCD4EB8F0807E4B',
    '3202D9B97317E76B90DF8582ED3C0DED9EDCA2011E1677CB995EB2102FF6D7B8',
    '3590911E73A78A727AC9B5606278D07F62C996130B31726947C3CCFF487C0A3A',
    '37FF94670060521613305CF8A12341CC3284EA2EFE01A216866BE2A6950A4F0D',
    '39C97F4EC42207BFEDF7C6401F057BF0E1C0D286E04CC8689F88E225BA286043',
    '43F99566D6E3B653599B3AC5F6E39E825DC494BC10639750607B391860B54F06',
    '451B34E263001276B9443CBC7EC716D85AFC2C082773AB4D1CD61EDDB63A55AD',
    '452460EF31B551E604308EE6C679E4431B504D8F6BE204B1B7214E6CECEF25F0',
    '4ACCCF2E84C814F6D4008543E8468AC6F9AAB51A86F4D328B1713CF280300FF7',
    '4E5C2F22F53C51AD171439EE0CEEA52FE0ADD41EAA152E36945B0EC0850D49A9',
    '52DE6BCC4789A0DEED1E952903F3FEB5F8A7AA596B730B0DDC9A7080F40B8439',
    '5F2EC8A6D192E2849DCB8696F75F3B24EE7A9895A477E1CCEF293C95BA9147F1',
    '61E59A360EA4B69BE4A5073A7724EB8A2684E595DC2A7194D2795F9CE303419F',
    '76CEF78F7A7C0B1C8E9BB59F3FB37CBA8FA78C6B7BE85B16CCDB5577EC78D49B',
    '7A522F4E1FDF67648444E86FC9AD502B4F2C2B3A3EDBA5DE3C8A55B4AA93B8CE',
    '7C6B9BAB248C4026F2AA3856B975706165F80B687DD39FDB5E193443F3481FDD',
    '8554A2408A9CB3521852137958DAD2946CA7AEDE1F3A0DBADC3FAA34C62E89F1',
    '8732E2889CD0DB8377BE1FA013AEACC83DFF8FECC3558CB85B51D7732E9918FC',
    '8C7E637059FD677B31EEB7600D86C04B113EFCD184BEB7EA039FD1D81B7AC34F',
    '978EB4322D79F520BB44A683A5C73B5A9660EBE4FDAAF2CC49BFC14FA739F301',
    '9CAE2998AE573B24CB64C767C127D7097FC6535BCF87D5E65C66B4BDEF1EA1E0',
    'B7E4648C51BADB70D63181694ACFF82C1E8CBB729E3C1008EBB75BD4DE0F3989',
    'D85129E6CBF5B6F93B111A6322B80372BDB99F85B69749398271164F8F5A6843',
    'DE62C53D0C6F036003E342A289BF527C69E3B08C0499E8954EB015B18E5A12E6',
    'E099074FD0159E384A5441444C63D94DD55C420EFCCC09F2192094C8683E604B',
    'E76A61AA514303383C8EA6EDE8CC6C19AD6364E634240ABFB0F8858D096E4D03',
    'F7BBC7C00F6CB8FC9E3F88B3BA7D1962CFCE149C057AC98184CCC2B784F6E225',
    'F911B76858C315354A0862729ACE16D93EEC47467C01A525BE86A411F16D522D'
  )
  'data\script.wpg|script\operation_step_reward_info.xml' = @(
    '05CEABE5011E549ABEFAFE7E852E064B73A261230E88F35435BA23BBC6B72F13',
    '9F5C942F9C53998AFBB551339F9805E048DFF7B1428E53E087E96ED7A95EAB26',
    'C0196828EDED27792CB83B553E5BFB0B8217E806C0E568982B93CF70DAD700C7',
    'CF906DB8CBF44BE8E4F9EADF3B4475D4F85335D7EE1547ED9EC77CE694EA5140',
    'EC9CC809865E790EFC0E943993D22685F370A7F9AD4A5C9E261C373133DF45D5'
  )
  'data\ui.wpg|ui\main_menu_view.gfx' = @(
    '69D2EDC94C7ABF7BFFB08E586201C367FF0D224B0CFE21B1A2D65FAD5A0CA6F4',
    '80089FF827B8ECB0D77CEB2F18383424F6D35A7C17E3B92C7F1A40A5FC1DF753'
  )
  'data\script.wpg|script\item_list.xml' = @(
    '037C534FABC2EDADA2AA774640A85A138B1BB7AB4B3F31A852E4462507AD2F66',
    '1E917715CAB779B2991058F61E1B6ED98A64938948AF5C2947CE946CF2CED5E1',
    '316ABA0B820A11FD33EE07A1ADB5A14A5A45AA630C50439CA44D3BC01F4608BA',
    '3B33762617FF1D6873EA4C211D4689D69AEFCBC0F9C0C8B5322C813158835C6A',
    '526891F0AB10CE69060592C3C130EA0E00E90EAB3F913FA448E0C2C6B2269802',
    '5446B7B17BE15D4DDBE696BDF76A864E6EC64B51E23867F2093497D3EFF631EA',
    '5709ABEA7BC2F720223FC254E533BCEB88C8D414AB5A2C718872EB4DA888C6F0',
    '57AC298AA2F4C3D9B0B64ECDAD7CAFDE553776B98D247D14B60D48A2CD2C38EF',
    '59B2D37C1242D4FC1F9C0CFE892F0E38862529F8C08C678149512AF036004C78',
    '684E058E17DD2AAF9918EE599F961CADC32CBB12ED490FFCA319E6659418B4B7',
    '7152FCB48E5A5400A96E912E6FCFF92075C95F83EBCFE7D4E4A0AED8597ED06D',
    '722B1BA460557EF43EA5D17ABE700C93BE31CF2AC8D983ED2CEE8B85395A91B5',
    '74A08BCF0281ED64EFBA5994C54FEBD8282E1375E7BA2C9236236E17AD8A74CF',
    '76D8A5AAC07A5D0195ACDBB54939B232C8FBF9120F95D70A1E2CB85931048620',
    '7D64E41E41656758BF7DAE01C58C07B2B709DC9156B679F261D152EB738AFC4C',
    '865F34738F376103BF506D0063D78387E835DD945DF90C0FEC0AD41651980F98',
    '8DACA8DA9DE88AD1A79A8C09A24C24B499388DEF8A10B3F571EA371B61B01A12',
    '8E49D2E6EC7D62E1C09A7718211A349776730523BEDC9DC997FB6869F16DB79E',
    '91A54C33880C1085E8E07790C54A6ADE4177ABA187E30708B34A4CF38B26E123',
    '983DA85F7DBB4E5F0F079AD3079A1FF00E70968E2882E5C222556A8E3846BB5C',
    '9C3ED84A9F2E05091E82C867DECAFC1307E6467804D316C173D7B79C36AF2CA2',
    '9C5F47EFB9650450E40BA255DC6B29DEBFF21DB87B6049AE3789C095183A9098',
    'A294952207FCB36CA4BC85E1029C85E48BD23CB0F09D6C4AC3548A5187189D34',
    'ACABEA8F797250BCBE87BEF12E6B6644B2694C676FCF6C71D17A80BFB158D765',
    'B953CB06ABE66575F03CC60DD53C5F210D5C11E41588A4F525F77893A2025194',
    'BAD78E5E09C0B80DB894002FFC4DE7014941B08D77A06BD0A0FC7B3CE1C53D19',
    'BDD95C313A9B6A8F76ECAE5032729C707A48A3B91FAF8C388D0AD366ED1B26E3',
    'C5AF3C0F1A80A31553E61AE96D4B85E827C54339284D9191F52E886559026876',
    'CBB1648F5C2C4C38F0CFB1BC95DFEEEB38A2FC981EA8BE1F97C9837824EBCCE2',
    'CD278DF73B4D3AF672601A68371909F5BA488B50DED271C9EB1F6ADFC4D50D9B',
    'D2A8F714C4D059BFB3C54FFD90BC93AD935447AEEC96D5261E4C9A8907694376',
    'DC1DE03E79A2923CC222431398BA859393335BBACC79A894CE963BF69B6AF3D2',
    'DEA3A0A8D6E12F8B301059B81C00862CF20F8D97BC3D2E8B8F4B2A6DE91EAD73',
    'E021391C839C49484F23CCF601B6DF13DE047C2446EE222C613824F156032D04',
    'F4012B811EF134998DC7683A99832DF8F3C9711CB8EECEEEA503AEF440149D95',
    'F9592E797E3FB5B0530E9B4D38A37AB5E398983A8C181DA7BDE5AF144AC6790A',
    'F98E5C54505ACF79B941BF26A637FC15B58569D7DA68513C9EEC2EDB128B61E5',
    'FD9E5D782F021FB3A4BC5C9BCDC7A8F6DA2FC0F95456EC8E5532CDF7D627730F'
  )
  'data\script.wpg|script\localization_eng.xml' = @(
    '079165E6EC882B309F49F6988F4D648182932B4E991534DDD303B5356D4DA35B',
    '13239E728031F274E1D685DEA9432A9D2EB5F2E1450148519FEB462715982536',
    '1D7F019F8FE48687D79DF6F80A2C769FE7D76A13DB916D91753A6C5A3B4C7CBC',
    '270CD867B3104FE4157825CEBF724701C51199BA93C79E0B60677AA63917079A',
    '2B028214B8F0181E793C34E388D94350D09A98F317EBCF1269386178B448FE90',
    '31743DC51E4C68A6CF52200B7417255DE0C5987E72084B7B4169234B58A52B8D',
    '318880F3F0B57BF8F8FB6923353D305EE9110D4E57F11F920BD07821876FAD0B',
    '33876D689F714591A7A759364E6EA028659B8B6EA932EAB43EA647F943C04745',
    '3612E0C24ECFF7F76762B16B13827C356595DE7C0EE82A785D87EB02E58145CC',
    '361ACA8FEC0EAD610B512DD042AC9677E1C4E38AB41B739535EA7F102F7C7100',
    '3D4C45322CC28E97E58E1E6D7E39004D4083D856646959E443275CCAA4A86976',
    '400B885EE3A7352FE4C02CC0B607788BF9FA905CCF9E9C8567D80C9E8194763C',
    '45774F8E6322298EB39CFBC8B9A0554C9F76FD7E06CBA11EC07CF3DF0A28BCFC',
    '4CF33B1E26E19A032A6B56AB9B4D2CE3645D94E8D893ECA9210C15E1969A4794',
    '5345CC5F063238FDEBD4B29CDCF711C8D73C489E72494499B7BE3CD1A1A2D848',
    '58488DE5832785756BA29A4890896026C30FD125DC3D2C93C36FDCBB562B9D83',
    '8405B48E98ED11435647D0C9CAEB423143316542A25FACE1CCF167945C0CEF21',
    '88537D9C7AB06E9708BD5FF8A2DA54E5035948566B29F54BEEE2EDA4FBAA12FB',
    '9A436EA7FEA2AEB7CB48469C3781CE706E1C0AACC16ABCF39C482B31780DA395',
    'A8004390A2222C6DA2B604F264EE2430F282C2EDC9A2F403146FFF333DF63DC5',
    'AD62179224F7CC084319048C426EBB4A79F670CC8B5697111664ADBFF7B5DD32',
    'BBDAE62A32632019E3BEE4AB574B7172A47A9A786700E6F2C428CD40A7B3FDDE',
    'BFCF2FB356CBD498D434E03ECBEBD9D97DB56E01270F590640D126DD2041370F',
    'D521EE2C4FCF31058C7DC85FA01D0F56D1D9D97CF0C08045B52477609941A4B4',
    'D7BD2315DCC94432C207EF7857598415910B2213FF85F68B317A2E8FA20D6AEC',
    'DDBBF72BCE64D8FBC97ACCB98942FF53ABD3955F62EBB4E2D44D1BE1C041AA2E'
  )
  'data\ui.wpg|ui\lobby_start_view.gfx' = @(
    '0358AB325423087633118078F866C0C046337EAB04F168CD98039592B726211D',
    '4A548FA30CE1451546D07D6CFCC869CEEB150CB91F53EF78DEB4B951AEE0818C',
    '4D58BA54B9849AFCD688851F6A579E36B400E63FF83CCA7C2FE3F81E75A9C863',
    'EED0F95AA7C3C8ADD8D819E21ED17C47D8E8C0822FA92FAB8E07DC52B4A41718'
  )
  'data\script.wpg|script\mode\gamemode_info.xml' = @(
    '39DBEFA6CD1960ED9B3642A5C90FB91211A675A2A3B0FD0080BD7D330973452C',
    '4029D449530BD255161CA87359D49147415475CB88332208B453F9AAE923112C',
    '409B86E9B39988B442547300F404B62E33742BF38475E89BDDB2049B4293C893',
    'C7BFA97798BFD3AA5CB17F4BB3E9CF6922F287785890EC06DEE1C1278A0F51AD',
    'FA73BA8D278AF60C4F7D249F43E8752EB1ABBD5F32D3871B28A23F73D51D98FA'
  )
}
# Each by itself: one that can't be replaced leaves the game's own there, and the game runs with it.
foreach ($patchSlot in $gameSlots) {
  try {
    $slotPath = Join-Path $packageRoot $patchSlot.Slot
    $slotArchive = Join-Path $labRoot $patchSlot.Archive
    Assert-Hash `
      -Path $slotPath `
      -Expected $patchSlot.Expected `
      -Description $patchSlot.Description
    if (Test-Path -LiteralPath $slotArchive -PathType Leaf) {
      $knownKey = $patchSlot.Archive + '|' + $patchSlot.Entry
      if ($knownSlots.ContainsKey($knownKey)) {
        $slotOutput = & $pythonExe -I -B $wpgPatch $slotArchive $patchSlot.Entry '--slot' $slotPath $patchSlot.Game ($knownSlots[$knownKey] -join ',') 2>&1
      } else {
        $slotOutput = & $pythonExe -I -B $wpgPatch $slotArchive $patchSlot.Entry '--slot' $slotPath $patchSlot.Game 2>&1
      }
      if ($LASTEXITCODE -ne 0) {
        throw ($slotOutput | Out-String)
      }
      Write-Host "$($patchSlot.Entry): $slotOutput"
    }
  }
  catch {
    Write-Host "$($patchSlot.Entry) was not replaced: $($_.Exception.Message)"
  }
}

# What only other launchers of this project change: the game's own again, where a copy of it was kept.
$retiredSlots = @(
  @{ Archive = 'data\ui.wpg'; Entry = 'ui\img\intro_title.jpg' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\mode\gamemode_gg.lua' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\game_config.lua' },
  @{ Archive = 'data\ui.wpg'; Entry = 'ui\xml\mode_string.xml' },
  @{ Archive = 'data\map_apartment.wpg'; Entry = 'map\pvp\apartment\apartment.bsn' },
  @{ Archive = 'data\map_riverside.wpg'; Entry = 'map\pvp\riverside\minimap_riverside.png' },
  @{ Archive = 'data\map_riverside.wpg'; Entry = 'map\pvp\riverside\riverside.bsn' },
  @{ Archive = 'data\map_riverside.wpg'; Entry = 'map\pvp\riverside\riverside.lua' },
  @{ Archive = 'data\map_riverside.wpg'; Entry = 'map\pvp\riverside\riverside.trg' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\attach_info.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\camo.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\client_ani.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\client_trigger.lua' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\connection_reward.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\gun_info.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\ingame_item_info.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\item_level_info.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\item_pickup_sound.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\level_info.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\local_dictionary_chs.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\local_dictionary_cht.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\local_dictionary_eng.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\local_dictionary_esp.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\local_dictionary_fre.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\local_dictionary_ger.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\local_dictionary_ita.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\local_dictionary_jpn.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\local_dictionary_kor.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\local_dictionary_pol.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\local_dictionary_por.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\local_dictionary_rus.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\local_dictionary_swe.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\local_dictionary_tur.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\localization_chs.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\localization_cht.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\localization_esp.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\localization_fre.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\localization_ger.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\localization_gmg.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\localization_ita.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\localization_jpn.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\localization_kor.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\localization_pol.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\localization_por.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\localization_rus.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\localization_swe.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\localization_tur.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\localization_wpg.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\mode\gamemode_box.lua' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\mode\gamemode_crs.lua' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\mode\gamemode_cyb.lua' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\mode\gamemode_dem_b.lua' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\mode\gamemode_ffw.lua' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\mode\gamemode_fir.lua' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\mode\gamemode_frn.lua' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\mode\gamemode_knf.lua' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\mode\gamemode_rokm.lua' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\mode\gamemode_snit.lua' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\mode\gamemode_take.lua' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\mode_match_info.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\npc_modifier.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\objectdef.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\random_box_info.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\shop_model_info.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\skill_info.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\skin_info.xml' },
  @{ Archive = 'data\script.wpg'; Entry = 'script\weaponoption.xml' },
  @{ Archive = 'data\sound_weapon.wpg'; Entry = 'sound\weapon\weapon.fev' },
  @{ Archive = 'data\sound_weapon.wpg'; Entry = 'sound\weapon\weapon_hk417.fsb' },
  @{ Archive = 'data\sound_weapon.wpg'; Entry = 'sound\weapon\weapon_inspect_music.fsb' },
  @{ Archive = 'data\sound_weapon.wpg'; Entry = 'sound\weapon\weapon_m240lws.fsb' },
  @{ Archive = 'data\sound_weapon.wpg'; Entry = 'sound\weapon\weapon_sa58osw.fsb' },
  @{ Archive = 'data\sound_weapon.wpg'; Entry = 'sound\weapon\weapon_tar21.fsb' },
  @{ Archive = 'data\ui.wpg'; Entry = 'ui\custom_list_view.gfx' },
  @{ Archive = 'data\ui.wpg'; Entry = 'ui\custom_room_view.gfx' },
  @{ Archive = 'data\ui.wpg'; Entry = 'ui\custom_setting_view.gfx' },
  @{ Archive = 'data\ui.wpg'; Entry = 'ui\game_result_view.gfx' },
  @{ Archive = 'data\ui.wpg'; Entry = 'ui\hud_cyb_view.gfx' },
  @{ Archive = 'data\ui.wpg'; Entry = 'ui\hud_object_view.gfx' },
  @{ Archive = 'data\ui.wpg'; Entry = 'ui\inven_list_view.gfx' },
  @{ Archive = 'data\ui.wpg'; Entry = 'ui\item_list_view.gfx' },
  @{ Archive = 'data\ui.wpg'; Entry = 'ui\lobby_chat_view.gfx' },
  @{ Archive = 'data\ui.wpg'; Entry = 'ui\matching_view.gfx' },
  @{ Archive = 'data\ui.wpg'; Entry = 'ui\option_video_view.gfx' },
  @{ Archive = 'data\ui.wpg'; Entry = 'ui\option_video_view_ingame.gfx' },
  @{ Archive = 'data\ui.wpg'; Entry = 'ui\party_view.gfx' },
  @{ Archive = 'data\ui.wpg'; Entry = 'ui\play_view.gfx' },
  @{ Archive = 'data\ui.wpg'; Entry = 'ui\popup_clan_mark.gfx' },
  @{ Archive = 'data\ui.wpg'; Entry = 'ui\popup_namechange.gfx' },
  @{ Archive = 'data\ui.wpg'; Entry = 'ui\randombox_view.gfx' },
  @{ Archive = 'data\ui.wpg'; Entry = 'ui\report_view.gfx' },
  @{ Archive = 'data\weapon_option.wpg'; Entry = 'weapon\option\silencer\mp7_ep_silencer.msh' },
  @{ Archive = 'data\weapon_option.wpg'; Entry = 'weapon\option\silencer\siilencer_r_p.msh' },
  @{ Archive = 'data\weapon_option.wpg'; Entry = 'weapon\option\silencer\siilencer_r_p_garden.msh' },
  @{ Archive = 'data\weapon_option.wpg'; Entry = 'weapon\option\silencer\siilencer_r_pst.msh' },
  @{ Archive = 'data\weapon_option.wpg'; Entry = 'weapon\option\silencer\silencer_honeybee.msh' },
  @{ Archive = 'data\weapon_sw.wpg'; Entry = 'weapon\sw\crossbow\crossbowb_m.dds' },
  @{ Archive = 'data\weapon_sw.wpg'; Entry = 'weapon\sw\ops\ops_1_m.dds' },
  @{ Archive = 'data\weapon_option.wpg'; Entry = 'weapon\option\uppermount\option_glass_01_s.dds' },
  @{ Archive = 'data\weapon_option.wpg'; Entry = 'weapon\option\uppermount\option_glass_01_d.dds' },
  @{ Archive = 'data\weapon_option.wpg'; Entry = 'weapon\option\uppermount\option_glass_02_d.dds' },
  @{ Archive = 'data\weapon_option.wpg'; Entry = 'weapon\option\uppermount\dragunov_scope_reticle.dds' },
  @{ Archive = 'data\weapon_option.wpg'; Entry = 'weapon\option\uppermount\hit_scope_1_reticle.dds' },
  @{ Archive = 'data\weapon_option.wpg'; Entry = 'weapon\option\uppermount\kar98k_reticle.dds' },
  @{ Archive = 'data\weapon_option.wpg'; Entry = 'weapon\option\uppermount\psg1_scope_reticle.dds' },
  @{ Archive = 'data\weapon_option.wpg'; Entry = 'weapon\option\uppermount\scopetype1_1_reticle.dds' },
  @{ Archive = 'data\weapon_option.wpg'; Entry = 'weapon\option\uppermount\swissarms4x32_reticle.dds' },
  @{ Archive = 'data\weapon_option.wpg'; Entry = 'weapon\option\uppermount\variant_sight_reticle.dds' },
  @{ Archive = 'data\weapon_option.wpg'; Entry = 'weapon\option\uppermount\variant_sight_reticle_ep.dds' },
  @{ Archive = 'data\weapon_option.wpg'; Entry = 'weapon\option\uppermount\viper_1_reticle.dds' }
)
foreach ($retiredSlot in $retiredSlots) {
  try {
    $retiredArchive = Join-Path $labRoot $retiredSlot.Archive
    if (Test-Path -LiteralPath $retiredArchive -PathType Leaf) {
      $retiredOutput = & $pythonExe -I -B $wpgPatch $retiredArchive $retiredSlot.Entry '--restore' 2>&1
      if ($LASTEXITCODE -ne 0) {
        throw ($retiredOutput | Out-String)
      }
      Write-Host "$($retiredSlot.Entry): $retiredOutput"
    }
  }
  catch {
    Write-Host "$($retiredSlot.Entry) was not restored: $($_.Exception.Message)"
  }
}

# Archives that another launcher put in front of the game's own (guns, maps, pictures): out of the game's list. Never fatal.
try {
  $archivesOutput = & $pythonExe -I -B (Join-Path $packageRoot 'src\other_archives.py') $labRoot 2>&1
  if ($LASTEXITCODE -ne 0) {
    throw ($archivesOutput | Out-String)
  }
  Write-Host "Other launchers' archives: $archivesOutput"
}
catch {
  Write-Host "The game's list of archives was not checked: $($_.Exception.Message)"
}

# The game's program with this launcher's changes (src\exe_patch.py). It is made from the game's own, which stays as
# ironsight.exe.retail; "already patched" when there is nothing to do. The launcher starts no other: a failure here
# stops the preparation.
$exePatch = Join-Path $packageRoot 'src\exe_patch.py'
$exeOutput = & $pythonExe -I -B $exePatch $labExe 2>&1
if ($LASTEXITCODE -ne 0) {
  throw "ironsight.exe could not be patched: $($exeOutput | Out-String)"
}
Assert-Hash `
  -Path $labExe `
  -Expected $expectedPatchedExeHash `
  -Description 'The patched game executable'
Write-Host "ironsight.exe: $exeOutput"

Write-Result 'OK'
Write-Host 'The game is prepared for this launcher.'
