"byod1" = {
  name               = "BYOD1"
  desc               = "BYOD1 - windows 10 standalone - {{ip_range}}.33"
  cores              = 2
  memory             = 4096
  clone              = "Windows10_22h2_x64"
  dns                = "{{ip_range}}.10"
  ip                 = "{{ip_range}}.33/24"
  gateway            = "{{ip_range}}.1"
}
