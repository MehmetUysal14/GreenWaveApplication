# Nihai değerlendirme: final_config.json ile birebir aynı parametreler.
# C# API çalışırken, proje kök dizininde çalıştırın.
python evaluate.py `
  --seeds 2001 2002 2003 2004 2005 2006 2007 2008 2009 2010 2011 2012 2013 2014 2015 `
  --scale 1.2 --penetration 0.20 `
  --activation-dist 250 --min-eco-kmh 25 --slowdown-sec 0.5 `
  --apply-actions DECELERATE_GLIDE `
  --tag final --out-dir results_final
