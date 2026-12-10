window.__ModuleLoader__.load({
  id: '@local/forma',
  factory(require) {
    const React = require('react');
    const h = React.createElement;

    // Procedural texture generators using Canvas
    const TextureGenerator = {
      // Generate a procedural texture and return as DataURL
      generate(type, width, height, params = {}) {
        const canvas = document.createElement('canvas');
        canvas.width = width;
        canvas.height = height;
        const ctx = canvas.getContext('2d');
        
        switch(type) {
          case 'checker':
            this._drawChecker(ctx, width, height, params.color1 || '#ffffff', params.color2 || '#000000', params.size || 8);
            break;
          case 'gradient':
            this._drawGradient(ctx, width, height, params.direction || 'horizontal', params.color1 || '#ffffff', params.color2 || '#000000');
            break;
          case 'noise':
            this._drawNoise(ctx, width, height, params.scale || 0.1, params.opacity || 0.5);
            break;
          case 'grid':
            this._drawGrid(ctx, width, height, params.spacing || 10, params.color || '#000000', params.thickness || 1);
            break;
          case 'dots':
            this._drawDots(ctx, width, height, params.spacing || 10, params.size || 2, params.color || '#000000');
            break;
          case 'stripes':
            this._drawStripes(ctx, width, height, params.spacing || 10, params.angle || 45, params.color || '#000000');
            break;
          case 'solid':
          default:
            ctx.fillStyle = params.color || '#808080';
            ctx.fillRect(0, 0, width, height);
        }
        
        return canvas.toDataURL('image/png');
      },
      
      _drawChecker(ctx, w, h, c1, c2, size) {
        const cols = Math.ceil(w / size);
        const rows = Math.ceil(h / size);
        for (let r = 0; r < rows; r++) {
          for (let c = 0; c < cols; c++) {
            ctx.fillStyle = (r + c) % 2 === 0 ? c1 : c2;
            ctx.fillRect(c * size, r * size, size, size);
          }
        }
      },
      
      _drawGradient(ctx, w, h, dir, c1, c2) {
        const grad = dir === 'vertical' 
          ? ctx.createLinearGradient(0, 0, 0, h)
          : ctx.createLinearGradient(0, 0, w, 0);
        grad.addColorStop(0, c1);
        grad.addColorStop(1, c2);
        ctx.fillStyle = grad;
        ctx.fillRect(0, 0, w, h);
      },
      
      _drawNoise(ctx, w, h, scale, opacity) {
        const img = ctx.createImageData(w, h);
        const data = img.data;
        for (let i = 0; i < data.length; i += 4) {
          const v = Math.random() * 255 * opacity;
          data[i] = data[i + 1] = data[i + 2] = v;
          data[i + 3] = 255;
        }
        ctx.putImageData(img, 0, 0);
      },
      
      _drawGrid(ctx, w, h, spacing, color, thickness) {
        ctx.strokeStyle = color;
        ctx.lineWidth = thickness;
        ctx.beginPath();
        for (let x = 0; x <= w; x += spacing) {
          ctx.moveTo(x, 0);
          ctx.lineTo(x, h);
        }
        for (let y = 0; y <= h; y += spacing) {
          ctx.moveTo(0, y);
          ctx.lineTo(w, y);
        }
        ctx.stroke();
      },
      
      _drawDots(ctx, w, h, spacing, size, color) {
        ctx.fillStyle = color;
        for (let y = size; y < h; y += spacing) {
          for (let x = size; x < w; x += spacing) {
            ctx.beginPath();
            ctx.arc(x, y, size / 2, 0, Math.PI * 2);
            ctx.fill();
          }
        }
      },
      
      _drawStripes(ctx, w, h, spacing, angle, color) {
        ctx.strokeStyle = color;
        ctx.lineWidth = 1;
        const rad = angle * Math.PI / 180;
        const len = Math.sqrt(w * w + h * h);
        
        ctx.beginPath();
        for (let i = -len; i < len; i += spacing) {
          const x1 = i * Math.cos(rad + Math.PI / 2);
          const y1 = i * Math.sin(rad + Math.PI / 2);
          const x2 = i * Math.cos(rad - Math.PI / 2);
          const y2 = i * Math.sin(rad - Math.PI / 2);
          ctx.moveTo(x1 + w / 2, y1 + h / 2);
          ctx.lineTo(x2 + w / 2, y2 + h / 2);
        }
        ctx.stroke();
      }
    };

    // Extract dominant color from texture
    function extractDominantColor(dataUrl) {
      return new Promise((resolve) => {
        const img = new Image();
        img.onload = () => {
          const canvas = document.createElement('canvas');
          canvas.width = 64;
          canvas.height = 64;
          const ctx = canvas.getContext('2d');
          ctx.drawImage(img, 0, 0, 64, 64);
          const data = ctx.getImageData(0, 0, 64, 64).data;
          
          const colorMap = new Map();
          for (let i = 0; i < data.length; i += 4) {
            const r = data[i];
            const g = data[i + 1];
            const b = data[i + 2];
            const key = `${r},${g},${b}`;
            colorMap.set(key, (colorMap.get(key) || 0) + 1);
          }
          
          let maxCount = 0;
          let dominant = [128, 128, 128];
          for (const [key, count] of colorMap) {
            if (count > maxCount) {
              maxCount = count;
              dominant = key.split(',').map(Number);
            }
          }
          
          const toHex = (r, g, b) => '#' + [r, g, b].map(x => x.toString(16).padStart(2, '0')).join('');
          resolve({ 
            hex: toHex(...dominant),
            rgb: `rgb(${dominant[0]}, ${dominant[1]}, ${dominant[2]})`
          });
        };
        img.src = dataUrl;
      });
    }

    // PBR Material parameters
    const defaultMaterial = {
      name: 'new-material',
      color: '#3b82f6',
      metallic: 0.0,
      roughness: 0.5,
      emissive: '#000000',
      transmission: 0.0,
      ior: 1.33,
      alpha: 1.0,
      doubleSided: true,
      texture: null
    };

    function FormaFloatingPanel() {
      const [open, setOpen] = React.useState(false);
      const [activeTab, setActiveTab] = React.useState('editor');
      const [code, setCode] = React.useState(`// Forma-Pipe example
box(10, 10, 10)`);
      const [status, setStatus] = React.useState('Готов');
      const [material, setMaterial] = React.useState(defaultMaterial);
      const [texturePreview, setTexturePreview] = React.useState(null);
      const [textureType, setTextureType] = React.useState('checker');
      const [textureParams, setTextureParams] = React.useState({
        color1: '#ffffff',
        color2: '#000000',
        size: 8,
        direction: 'horizontal',
        scale: 0.1,
        opacity: 0.5,
        spacing: 10,
        angle: 45
      });
      const [previewUrl, setPreviewUrl] = React.useState(null);
      const [showTextureEditor, setShowTextureEditor] = React.useState(false);

      // Texture type options with their params
      const textureOptions = [
        { value: 'checker', label: 'Шахматка', params: ['color1', 'color2', 'size'] },
        { value: 'gradient', label: 'Градиент', params: ['direction', 'color1', 'color2'] },
        { value: 'noise', label: 'Шум', params: ['scale', 'opacity'] },
        { value: 'grid', label: 'Сетка', params: ['spacing', 'color'] },
        { value: 'dots', label: 'Точки', params: ['spacing', 'size', 'color'] },
        { value: 'stripes', label: 'Полосы', params: ['spacing', 'angle', 'color'] },
        { value: 'solid', label: 'Сплошной', params: ['color'] }
      ];

      const currentTextureOption = textureOptions.find(t => t.value === textureType) || textureOptions[0];

      const generateTexture = () => {
        const textureDataUrl = TextureGenerator.generate(textureType, 256, 256, textureParams);
        setTexturePreview(textureDataUrl);
        
        // Auto-extract color for material
        extractDominantColor(textureDataUrl).then(colorInfo => {
          setMaterial(m => ({ ...m, color: colorInfo.hex, texture: textureDataUrl }));
        });
      };

      // Generate texture on mount and when params change
      React.useEffect(() => {
        generateTexture();
      }, [textureType, textureParams]);

      // Create Forma-Pipe code with material and texture
      const createFormaCode = () => {
        const textureBase64 = material.texture ? material.texture.split(',')[1] : '';
        
        const code = `
// Forma-Pipe с материалом и текстурой
box(10, 10, 10) | mat(
  color="${material.color}",
  metallic=${material.metallic},
  roughness=${material.roughness},
  emissive="${material.emissive}",
  transmission=${material.transmission},
  ior=${material.ior},
  alpha=${material.alpha},
  double_sided=${material.doubleSided}
)
`.trim();
        
        setCode(code);
      };

      const runCode = async () => {
        setStatus('Выполняю код Forma-Pipe...');
        try {
          const result = await window.__MCP_CLIENT__.callTool('forma__eval', {
            code: code,
            strict: true
          });
          setStatus('Успешно! Загрузка превью...');
          
          // Try to export as GLB for preview
          try {
            await window.__MCP_CLIENT__.callTool('forma__export', {
              path: 'preview.glb',
              scene: true
            });
            setPreviewUrl('preview.glb');
          } catch (e) {
            // Render PNG preview if GLB not supported
            const pngResult = await window.__MCP_CLIENT__.callTool('forma__export', {
              path: 'preview.png',
              size: 512
            });
            setPreviewUrl('preview.png');
          }
          
          setStatus('Готово! Нажмите для просмотра');
        } catch (error) {
          setStatus(`Ошибка: ${error.message || 'Неизвестная ошибка'}`);
        }
      };

      const handleTextureParamChange = (param, value) => {
        setTextureParams(prev => ({ ...prev, [param]: value }));
      };

      // Material change triggers texture update
      React.useEffect(() => {
        if (material.texture) {
          const url = new URL(material.texture);
          extractDominantColor(material.texture).then(colorInfo => {
            setMaterial(m => ({ ...m, color: colorInfo.hex, rgb: colorInfo.rgb }));
          });
        }
      }, [material.texture]);

      const applyMaterial = () => {
        createFormaCode();
      };

      return h('div', {
        style: {
          position: 'fixed',
          bottom: '24px',
          right: '24px',
          zIndex: 9999,
          fontFamily: 'system-ui, sans-serif',
          width: '360px',
          maxHeight: '500px',
          overflow: 'hidden'
        }
      }, [
        // Header button
        h('button', {
          onClick: () => setOpen(!open),
          style: {
            background: '#3b82f6',
            color: '#ffffff',
            border: 'none',
            borderRadius: '12px',
            padding: '10px 16px',
            fontSize: '14px',
            fontWeight: '600',
            cursor: 'pointer',
            boxShadow: '0 4px 12px rgba(59,130,246,0.35)'
          },
        }, open ? '▲ Forma 3D' : '▼ Forma 3D'),
        
        open && h('div', {
          style: {
            position: 'absolute',
            bottom: '56px',
            right: '0',
            width: '340px',
            height: '440px',
            padding: '12px',
            background: '#f9fafb',
            border: '1px solid #e5e7eb',
            borderRadius: '8px',
            boxShadow: '0 8px 24px rgba(0,0,0,0.15)',
            display: 'flex',
            flexDirection: 'column',
            overflow: 'hidden'
          },
        }, [
          // Tabs
          h('div', {
            style: {
              display: 'flex',
              gap: '4px',
              marginBottom: '8px',
              borderBottom: '1px solid #e5e7eb'
            }
          }, [
            h('button', {
              onClick: () => setActiveTab('editor'),
              style: {
                padding: '6px 12px',
                background: activeTab === 'editor' ? '#3b82f6' : '#f3f4f6',
                color: activeTab === 'editor' ? '#fff' : '#111827',
                border: 'none',
                borderRadius: '4px 4px 0 0',
                cursor: 'pointer',
                fontSize: '12px'
              }
            }, 'Код'),
            h('button', {
              onClick: () => setActiveTab('material'),
              style: {
                padding: '6px 12px',
                background: activeTab === 'material' ? '#3b82f6' : '#f3f4f6',
                color: activeTab === 'material' ? '#fff' : '#111827',
                border: 'none',
                borderRadius: '4px 4px 0 0',
                cursor: 'pointer',
                fontSize: '12px'
              }
            }, 'Материал'),
            h('button', {
              onClick: () => setActiveTab('texture'),
              style: {
                padding: '6px 12px',
                background: activeTab === 'texture' ? '#3b82f6' : '#f3f4f6',
                color: activeTab === 'texture' ? '#fff' : '#111827',
                border: 'none',
                borderRadius: '4px 4px 0 0',
                cursor: 'pointer',
                fontSize: '12px'
              }
            }, 'Текстуры'),
            h('button', {
              onClick: () => setActiveTab('preview'),
              style: {
                padding: '6px 12px',
                background: activeTab === 'preview' ? '#3b82f6' : '#f3f4f6',
                color: activeTab === 'preview' ? '#fff' : '#111827',
                border: 'none',
                borderRadius: '4px 4px 0 0',
                cursor: 'pointer',
                fontSize: '12px'
              }
            }, 'Превью')
          ]),
          
          // Tab content
          activeTab === 'editor' && h(React.Fragment, null, [
            h('textarea', {
              value: code,
              onChange: (e) => setCode(e.target.value),
              rows: 8,
              style: {
                width: '100%',
                padding: '8px',
                fontFamily: 'monospace',
                fontSize: '12px',
                border: '1px solid #d1d5db',
                borderRadius: '4px',
                resize: 'vertical',
                marginBottom: '8px'
              }
            }, null),
            h('div', { style: { display: 'flex', gap: '8px' } }, [
              h('button', {
                onClick: runCode,
                style: {
                  flex: 1,
                  background: '#10b981',
                  color: '#fff',
                  border: 'none',
                  borderRadius: '4px',
                  padding: '8px',
                  cursor: 'pointer',
                  fontSize: '13px',
                  fontWeight: '500'
                }
              }, 'Выполнить'),
              h('button', {
                onClick: () => setCode(`// Примеры Forma-Pipe
// Коробка
box(10, 20, 30) | mat(color="#3b82f6", roughness=0.3)

// Сфера с материалом
sphere(5) | mat(color="#ef4444", metallic=1.0)

// Срезка
box(20, 20, 20) | cut(cylinder(3, 20))

// Слои
box(10, 10, 10) | shell(2)`),
                style: {
                  flex: 1,
                  background: '#6b7280',
                  color: '#fff',
                  border: 'none',
                  borderRadius: '4px',
                  padding: '8px',
                  cursor: 'pointer',
                  fontSize: '11px'
                }
              }, 'Шаблон')
            ]),
            h('div', { style: { fontSize: '11px', color: '#6b7280', marginTop: '4px' } }, `Статус: ${status}`)
          ]),
          
          activeTab === 'material' && h(React.Fragment, null, [
            h('div', { style: { marginBottom: '8px' } }, [
              h('label', { style: { display: 'block', fontSize: '11px', color: '#6b7280', marginBottom: '4px' } }, 'Цвет'),
              h('input', {
                type: 'color',
                value: material.color,
                onChange: (e) => setMaterial(m => ({ ...m, color: e.target.value })),
                style: { width: '100%', height: '24px', padding: 0, border: '1px solid #d1d5db', borderRadius: '4px' }
              }, null)
            ]),
            h('div', { style: { marginBottom: '8px' } }, [
              h('label', { style: { display: 'block', fontSize: '11px', color: '#6b7280', marginBottom: '4px' } }, 'Metallic'),
              h('input', {
                type: 'range',
                min: 0,
                max: 1,
                step: 0.01,
                value: material.metallic,
                onChange: (e) => setMaterial(m => ({ ...m, metallic: parseFloat(e.target.value) })),
                style: { width: '100%' }
              }, null),
              h('div', { style: { fontSize: '10px', color: '#9ca3af', textAlign: 'space-between' } }, 
                ['0: Диаметр', `${material.metallic.toFixed(2)}`, '1: Металл'])
            ]),
            h('div', { style: { marginBottom: '8px' } }, [
              h('label', { style: { display: 'block', fontSize: '11px', color: '#6b7280', marginBottom: '4px' } }, 'Roughness (Шероховатость)'),
              h('input', {
                type: 'range',
                min: 0,
                max: 1,
                step: 0.01,
                value: material.roughness,
                onChange: (e) => setMaterial(m => ({ ...m, roughness: parseFloat(e.target.value) })),
                style: { width: '100%' }
              }, null),
              h('div', { style: { fontSize: '10px', color: '#9ca3af', textAlign: 'space-between' } }, 
                ['Гладко', `${material.roughness.toFixed(2)}`, 'Шершаво'])
            ]),
            h('div', { style: { marginBottom: '8px' } }, [
              h('label', { style: { display: 'block', fontSize: '11px', color: '#6b7280', marginBottom: '4px' } }, 'Эмиссия (свет)'),
              h('input', {
                type: 'color',
                value: material.emissive,
                onChange: (e) => setMaterial(m => ({ ...m, emissive: e.target.value })),
                style: { width: '100%', height: '24px', padding: 0, border: '1px solid #d1d5db', borderRadius: '4px' }
              }, null)
            ]),
            h('div', { style: { marginBottom: '8px' } }, [
              h('label', { style: { display: 'block', fontSize: '11px', color: '#6b7280', marginBottom: '4px' } }, 'Transmittance (Прозрачность)'),
              h('input', {
                type: 'range',
                min: 0,
                max: 1,
                step: 0.01,
                value: material.transmission,
                onChange: (e) => setMaterial(m => ({ ...m, transmission: parseFloat(e.target.value) })),
                style: { width: '100%' }
              }, null),
              h('div', { style: { fontSize: '10px', color: '#9ca3af' } }, 
                `${material.transmission.toFixed(2)}: ${material.transmission > 0.5 ? 'Прозрачно' : 'Непрозрачно'}`)
            ]),
            h('div', { style: { marginBottom: '8px' } }, [
              h('label', { style: { display: 'block', fontSize: '11px', color: '#6b7280', marginBottom: '4px' } }, 'Alpha (Прозрачность)'),
              h('input', {
                type: 'range',
                min: 0,
                max: 1,
                step: 0.01,
                value: material.alpha,
                onChange: (e) => setMaterial(m => ({ ...m, alpha: parseFloat(e.target.value) })),
                style: { width: '100%' }
              }, null),
              h('div', { style: { fontSize: '10px', color: '#9ca3af' } }, 
                `alpha: ${material.alpha.toFixed(2)}`)
            ]),
            h('button', {
              onClick: applyMaterial,
              style: {
                width: '100%',
                background: '#3b82f6',
                color: '#fff',
                border: 'none',
                borderRadius: '4px',
                padding: '8px',
                cursor: 'pointer',
                fontSize: '13px',
                fontWeight: '500'
              }
            }, 'Применить материал к коду'),
            h('div', { style: { fontSize: '11px', color: '#9ca3af', marginTop: '4px' } }, 
              'PBR материал: цвет, metallic, roughness, emissive, transmission, ior, alpha')
          ]),
          
          activeTab === 'texture' && h(React.Fragment, null, [
            h('div', { style: { marginBottom: '8px' } }, [
              h('label', { style: { display: 'block', fontSize: '11px', color: '#6b7280', marginBottom: '4px' } }, 'Тип текстуры'),
              h('select', {
                value: textureType,
                onChange: (e) => setTextureType(e.target.value),
                style: { width: '100%', padding: '6px', border: '1px solid #d1d5db', borderRadius: '4px' }
              }, textureOptions.map(opt => 
                h('option', { value: opt.value }, opt.label)
              ))
            ]),
            ...currentTextureOption.params.map(param => 
              h('div', { style: { marginBottom: '8px' } }, [
                h('label', { style: { display: 'block', fontSize: '11px', color: '#6b7280', marginBottom: '4px' } }, param.replace(/([A-Z])/g, ' $1')),
                (() => {
                  const val = textureParams[param];
                  if (typeof val === 'number') {
                    return h('input', {
                      type: 'range',
                      min: param === 'size' || param === 'spacing' || param === 'angle' ? 1 : 0,
                      max: 100,
                      step: 1,
                      value: val,
                      onChange: (e) => handleTextureParamChange(param, parseInt(e.target.value)),
                      style: { width: '100%' }
                    }, null);
                  } else if (param === 'opacity' || param === 'scale') {
                    return h('input', {
                      type: 'range',
                      min: 0,
                      max: 1,
                      step: 0.01,
                      value: val,
                      onChange: (e) => handleTextureParamChange(param, parseFloat(e.target.value)),
                      style: { width: '100%' }
                    }, null);
                  } else if (param === 'direction') {
                    return h('select', {
                      value: val,
                      onChange: (e) => handleTextureParamChange(param, e.target.value),
                      style: { width: '100%', padding: '4px' }
                    }, [
                      h('option', { value: 'horizontal' }, 'Горизонтальная'),
                      h('option', { value: 'vertical' }, 'Вертикальная')
                    ]);
                  } else {
                    return h('input', {
                      type: 'color',
                      value: val,
                      onChange: (e) => handleTextureParamChange(param, e.target.value),
                      style: { width: '100%', height: '24px', padding: 0, border: '1px solid #d1d5db', borderRadius: '4px' }
                    }, null);
                  }
                })()
              ])
            ]),
            h('div', { style: { marginBottom: '8px', textAlign: 'center' } }, [
              texturePreview ? h('img', {
                src: texturePreview,
                style: { maxWidth: '100%', border: '1px solid #d1d5db', borderRadius: '4px' }
              }, null) : h('div', { style: { color: '#9ca3af', fontSize: '12px' } }, 'Нет превью')
            ]),
            h('div', { style: { marginBottom: '8px' } }, [
              h('button', {
                onClick: () => setMaterial(m => ({ ...m, texture: texturePreview })),
                disabled: !texturePreview,
                style: {
                  width: '100%',
                  background: texturePreview ? '#10b981' : '#9ca3af',
                  color: '#fff',
                  border: 'none',
                  borderRadius: '4px',
                  padding: '8px',
                  cursor: texturePreview ? 'pointer' : 'not-allowed',
                  fontSize: '13px',
                  fontWeight: '500'
                }
              }, 'Применить как текстуру'),
              h('button', {
                onClick: generateTexture,
                style: {
                  width: '100%',
                  marginTop: '4px',
                  background: '#3b82f6',
                  color: '#fff',
                  border: 'none',
                  borderRadius: '4px',
                  padding: '8px',
                  cursor: 'pointer',
                  fontSize: '13px',
                  fontWeight: '500'
                }
              }, 'Сгенерировать заново')
            ]),
            h('div', { style: { fontSize: '11px', color: '#6b7280', marginTop: '4px' } }, 
              'Procedural texture generation (2D Canvas)')
          ]),
          
          activeTab === 'preview' && h(React.Fragment, null, [
            previewUrl ? (
              previewUrl.endsWith('.glb') ? (
                h('div', { style: { textAlign: 'center' } }, [
                  h('div', { style: { padding: '16px', color: '#6b7280', fontSize: '14px' } },
                    'GLB файл создан. В реальном приложении здесь был бы 3D просмотрщик.'),
                  h('a', { 
                    href: previewUrl, 
                    download: 'forma-model.glb',
                    style: { 
                      display: 'inline-block', 
                      padding: '8px 16px', 
                      background: '#10b981', 
                      color: '#fff', 
                      borderRadius: '4px',
                      fontSize: '13px'
                    }
                  }, 'Скачать GLB')
                ])
              ) : (
                h('img', {
                  src: previewUrl,
                  style: { maxWidth: '100%', border: '1px solid #d1d5db', borderRadius: '4px' }
                }, null)
              )
            ) : (
              h('div', { style: { textAlign: 'center', color: '#6b7280', padding: '16px' } },
                'Нет превью. Выполните код в закладке "Код"')
            )
          ])
        ]),
      ]);
    }

    return {
      inject: ['slots'],
      apply(ctx) {
        ctx.slots.inject('shell.overlay', () => ctx.slots.register({
          name: 'shell.overlay',
          id: 'forma-floating-panel',
          order: 100,
          label: 'Forma 3D floating panel',
        }, FormaFloatingPanel));
        
        // Store MCP client reference for direct calls
        window.__MCP_CLIENT__ = ctx.mcp || {
          callTool: async (name, args) => {
            // Fallback: dispatch as tool call through the agent
            const [server, method] = name.split('__');
            return await window.__DSH__.dispatchTool({
              serverName: server,
              method: method,
              arguments: args
            });
          }
        };
      },
    };
  },
});