import os
import gzip
import xml.etree.ElementTree as ET

def convert_tls_to_actuated():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    
    # Klasördeki ağ dosyasını otomatik tespit et (.net.xml.gz veya .net.xml)
    gz_path = os.path.join(script_dir, "osm.net.xml.gz")
    xml_path = os.path.join(script_dir, "osm.net.xml")
    output_file = os.path.join(script_dir, "osm_actuated.net.xml")

    if os.path.exists(gz_path):
        print("Sıkıştırılmış osm.net.xml.gz bulundu, okunuyor...")
        with gzip.open(gz_path, 'rb') as f:
            tree = ET.parse(f)
    elif os.path.exists(xml_path):
        print("osm.net.xml bulundu, okunuyor...")
        tree = ET.parse(xml_path)
    else:
        print(f"HATA: {script_dir} klasöründe ne osm.net.xml ne de osm.net.xml.gz bulunamadı!")
        print("Klasördeki mevcut dosyalar:", os.listdir(script_dir))
        return

    root = tree.getroot()
    converted_count = 0

    for tl in root.findall('tlLogic'):
        if tl.get('type') == 'static':
            tl.set('type', 'actuated')
            ET.SubElement(tl, 'param', {'key': 'max-gap', 'value': '3.0'})
            ET.SubElement(tl, 'param', {'key': 'detector-gap', 'value': '2.0'})
            ET.SubElement(tl, 'param', {'key': 'passing-time', 'value': '1.9'})
            
            for phase in tl.findall('phase'):
                state = phase.get('state', '')
                if ('G' in state or 'g' in state) and ('y' not in state and 'Y' not in state):
                    phase.set('minDur', '5')
                    phase.set('maxDur', '45')
            converted_count += 1

    tree.write(output_file, encoding='utf-8', xml_declaration=True)
    print(f"Başarılı: Toplam {converted_count} kavşak 'actuated' tipine dönüştürüldü -> {output_file}")

if __name__ == "__main__":
    convert_tls_to_actuated()