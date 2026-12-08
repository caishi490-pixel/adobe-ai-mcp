var __LAYOUT = (function () {
  function required(value, field) {
    if (typeof value !== 'string' || !/\S/.test(value)) {
      throw new Error('缺少有效名称：' + field);
    }
    return value;
  }

  function number(value, field, min, max) {
    if (typeof value !== 'number' || !isFinite(value) || value < min || value > max) {
      throw new Error(field + ' 必须是 ' + min + ' 至 ' + max + ' 之间的数字');
    }
    return value;
  }

  function named(collection, name, label, optional) {
    var found = null;
    for (var i = 0; i < collection.length; i++) {
      if (collection[i].name !== name) { continue; }
      if (found) { throw new Error(label + '有重名：' + name); }
      found = collection[i];
    }
    if (!found && !optional) { throw new Error('找不到' + label + '：' + name); }
    return found;
  }

  function editable(item) {
    for (var node = item; node && node.typename !== 'Document'; node = node.parent) {
      if (node.locked || node.hidden || (node.typename === 'Layer' && !node.visible)) {
        throw new Error('对象或上级容器已锁定或隐藏：' + node.name);
      }
    }
  }

  function objects(d, names, minimum) {
    if (!(names instanceof Array) || names.length < minimum || names.length > 50) {
      throw new Error('items 需要提供 ' + minimum + ' 至 50 个对象名称');
    }
    var found = [], i, j, item, other;
    for (i = 0; i < names.length; i++) {
      item = named(d.pageItems, required(names[i], 'items'), '对象');
      editable(item);
      for (j = 0; j < found.length; j++) {
        if (item === found[j]) { throw new Error('重复选取了对象：' + item.name); }
        for (other = item.parent; other && other.typename === 'GroupItem'; other = other.parent) {
          if (other === found[j]) { throw new Error('请勿同时选取编组和组内对象'); }
        }
        for (other = found[j].parent; other && other.typename === 'GroupItem'; other = other.parent) {
          if (other === item) { throw new Error('请勿同时选取编组和组内对象'); }
        }
      }
      found.push(item);
    }
    return found;
  }

  function layerByName(layers, name) {
    var result = null;
    for (var i = 0; i < layers.length; i++) {
      var layer = layers[i];
      var child = layerByName(layer.layers, name);
      if (layer.name === name) {
        if (child || result) { throw new Error('图层有重名：' + name); }
        result = layer;
      } else if (child) {
        if (result) { throw new Error('图层有重名：' + name); }
        result = child;
      }
    }
    return result;
  }

  function describeLayer(layer) {
    var children = [];
    for (var i = 0; i < layer.layers.length; i++) { children.push(describeLayer(layer.layers[i])); }
    return {name: layer.name, visible: layer.visible, locked: layer.locked, children: children};
  }

  function layers(d, a) {
    if (a.action === 'list') {
      var tree = [];
      for (var i = 0; i < d.layers.length; i++) { tree.push(describeLayer(d.layers[i])); }
      return {layers: tree, active: d.activeLayer.name};
    }
    var name = required(a.name, 'name');
    var target = layerByName(d.layers, name);
    if (a.new_name && a.new_name !== name && layerByName(d.layers, a.new_name)) {
      throw new Error('图层已存在：' + a.new_name);
    }
    if (a.action === 'create') {
      if (target) { throw new Error('图层已存在：' + name); }
      var parent = a.parent ? layerByName(d.layers, a.parent) : d;
      if (!parent) { throw new Error('找不到上级图层：' + a.parent); }
      editable(parent);
      target = parent.layers.add();
      target.name = name;
    } else {
      if (!target) { throw new Error('找不到图层：' + name); }
      if (a.action === 'move') {
        editable(target);
        var items = objects(d, a.items, 1);
        for (var j = items.length - 1; j >= 0; j--) {
          items[j].move(target, ElementPlacement.PLACEATBEGINNING);
        }
        return {name: target.name, moved: a.items};
      }
      if (a.action === 'activate') {
        editable(target);
        d.activeLayer = target;
      }
    }
    if (a.new_name && a.new_name !== target.name) {
      target.name = a.new_name;
    }
    if (typeof a.visible === 'boolean') { target.visible = a.visible; }
    if (typeof a.locked === 'boolean') { target.locked = a.locked; }
    return describeLayer(target);
  }

  function siblingParent(items) {
    var parent = items[0].parent;
    if (parent.typename !== 'Layer' && parent.typename !== 'GroupItem') {
      throw new Error('请选择图层或编组中的对象');
    }
    for (var i = 1; i < items.length; i++) {
      if (items[i].parent !== parent) { throw new Error('对象必须在同一图层或编组中'); }
    }
    return parent;
  }

  function groups(d, a) {
    if (a.action === 'ungroup' || a.action === 'release_clip') {
      var old = objects(d, [a.name], 1)[0];
      if (old.typename !== 'GroupItem') { throw new Error('目标不是编组'); }
      if (a.action === 'release_clip') {
        if (!old.clipped) { throw new Error('目标不是剪切组'); }
        for (var i = 0; i < old.pathItems.length; i++) {
          var path = old.pathItems[i];
          if (path.parent === old && path.clipping) { path.clipping = false; }
        }
        old.clipped = false;
        return {name: old.name, clipped: false};
      }
      if (old.clipped) { throw new Error('请先释放剪切蒙版'); }
      if (old.parent.typename === 'GroupItem') {
        // Selecting a nested group via the scripting DOM can promote the
        // selection to its top-level ancestor. Move only direct children.
        var children = [];
        for (var k = 0; k < old.pageItems.length; k++) {
          var child = old.pageItems[k];
          if (child.parent === old) { editable(child); children.push(child); }
        }
        for (k = 0; k < children.length; k++) { children[k].move(old, ElementPlacement.PLACEBEFORE); }
        old.remove();
      } else {
        withSelection(d, [old], function () { app.executeMenuCommand('ungroup'); });
      }
      return {ungrouped: a.name};
    }

    var name = required(a.name, 'name');
    if (named(d.pageItems, name, '对象', true)) { throw new Error('对象已存在：' + name); }
    var clip = a.action === 'clip';
    var names = a.items;
    if (clip && names instanceof Array) { names = [required(a.mask, 'mask')].concat(names); }
    var items = objects(d, names, clip ? 2 : 1);
    var container = siblingParent(items);
    if (clip && (items[0].typename !== 'PathItem' || !items[0].closed || items[0].clipping)) {
      throw new Error('蒙版需要一个普通的闭合路径');
    }
    var group = container.groupItems.add();
    group.move(items[0], ElementPlacement.PLACEBEFORE);
    group.name = name;
    for (var j = 0; j < items.length; j++) { items[j].move(group, ElementPlacement.PLACEATEND); }
    if (clip) {
      items[0].clipping = true;
      group.clipped = true;
    }
    return {name: group.name, bounds: __AMI.bounds(d, group, visibleBox(group)), clipped: Boolean(group.clipped)};
  }

  function withSelection(d, items, callback) {
    var current = d.selection;
    var prior = [], i;
    if (current && current.typename === 'TextRange') { throw new Error('请退出文字编辑后再操作'); }
    for (i = 0; current && i < current.length; i++) { prior.push(current[i]); }
    try {
      d.selection = null;
      for (i = 0; i < items.length; i++) { items[i].selected = true; }
      return callback();
    } finally {
      d.selection = null;
      for (i = 0; i < prior.length; i++) {
        try { prior[i].selected = true; } catch (ignored) {}
      }
    }
  }

  var pathfinderCommands = {
    unite: 'Live Pathfinder Add', subtract: 'Live Pathfinder Subtract',
    intersect: 'Live Pathfinder Intersect', exclude: 'Live Pathfinder Exclude'
  };

  function collectMarked(group, prefix, result) {
    for (var i = 0; i < group.pageItems.length; i++) {
      var child = group.pageItems[i];
      if (child.parent !== group) { continue; }
      if (child.name.indexOf(prefix) === 0) { result.push(child); }
      if (child.typename === 'GroupItem') { collectMarked(child, prefix, result); }
    }
  }

  function pathfinder(d, a) {
    var name = required(a.name, 'name');
    if (named(d.pageItems, name, '对象', true)) { throw new Error('对象已存在：' + name); }
    var items = objects(d, a.items, 2);
    siblingParent(items);
    var overlap = items[0].geometricBounds;
    for (var i = 0; i < items.length; i++) {
      var item = items[i];
      if (item.typename !== 'CompoundPathItem' &&
          (item.typename !== 'PathItem' || !item.closed || item.clipping || item.guides)) {
        throw new Error('布尔运算需要闭合路径或复合路径：' + item.name);
      }
      if (a.action === 'intersect' && i > 0) {
        var b = item.geometricBounds;
        overlap = [Math.max(overlap[0], b[0]), Math.min(overlap[1], b[1]),
                   Math.min(overlap[2], b[2]), Math.max(overlap[3], b[3])];
      }
    }
    if (a.action === 'intersect' && (overlap[0] >= overlap[2] || overlap[3] >= overlap[1])) {
      throw new Error('路径查找器没有得到可见路径，原对象已保留');
    }
    // Illustrator can expand or select the entire containing group. Isolate the
    // copied operands at the document level, then recover the result by name.
    var previousLayer = d.activeLayer;
    var scratch = d.layers.add();
    var shell = scratch.groupItems.add();
    var tempName = '__pathfinder_' + new Date().getTime();
    var inputPrefix = tempName + '_input_';
    shell.name = tempName;
    try {
      for (i = 0; i < items.length; i++) {
        var copy = items[i].duplicate(shell, ElementPlacement.PLACEATEND);
        copy.name = inputPrefix + i;
      }
      withSelection(d, [shell], function () {
        app.executeMenuCommand(pathfinderCommands[a.action]);
        app.executeMenuCommand('expandStyle');
      });
      shell = named(scratch.groupItems, tempName, '路径查找器结果', true);
      // Some results are replaced with a single native path instead of a group.
      if (!shell && scratch.pageItems.length === 1) {
        var resultPath = scratch.pageItems[0];
        if (resultPath.typename === 'PathItem' || resultPath.typename === 'CompoundPathItem') {
          shell = scratch.groupItems.add();
          resultPath.move(shell, ElementPlacement.PLACEATEND);
        }
      }
      if (!shell || !shell.pageItems.length || !shell.visibleBounds ||
          !shell.width || !shell.height) {
        throw new Error('路径查找器没有得到可见路径，原对象已保留');
      }
      var retained = [];
      collectMarked(shell, inputPrefix, retained);
      // Illustrator can leave all input paths unmodified on empty results.
      if (retained.length === items.length && (a.action === 'intersect' || a.action === 'subtract')) {
        throw new Error('路径查找器没有得到可见路径，原对象已保留');
      }
      for (i = 0; i < retained.length; i++) { retained[i].name = ''; }
      shell.move(items[0], ElementPlacement.PLACEBEFORE);
      shell.name = name;
      if (a.replace !== false) {
        for (i = 0; i < items.length; i++) { items[i].remove(); }
      }
      return {name: name, bounds: __AMI.bounds(d, shell), replaced: a.replace !== false};
    } finally {
      scratch.remove();
      d.activeLayer = previousLayer;
    }
  }

  function arrange(d, a) {
    var distribute = a.action.indexOf('distribute_') === 0;
    var items = objects(d, a.items, distribute ? 3 : 1);
    var records = [], bounds = [], i, j;
    for (i = 0; i < items.length; i++) {
      var box = visibleBox(items[i]);
      records.push({item: items[i], box: box, order: i});
      if (i === 0) { bounds = [box[0], box[1], box[2], box[3]]; }
      else {
        for (j = 0; j < 4; j++) {
          bounds[j] = (j === 0 || j === 3) ? Math.min(bounds[j], box[j]) : Math.max(bounds[j], box[j]);
        }
      }
    }
    if (a.relative_to === 'artboard') { bounds = __AMI.ab(d); }
    var vertical = /^(top|middle|bottom|distribute_vertical)$/.test(a.action);
    var lead = vertical ? 1 : 0;
    var tail = vertical ? 3 : 2;
    var sign = vertical ? -1 : 1;
    var next = bounds[lead] * sign, gap = 0;
    if (distribute) {
      var total = 0;
      records.sort(function (l, r) {
        return (l.box[lead] - r.box[lead]) * sign || l.order - r.order;
      });
      for (i = 0; i < records.length; i++) {
        total += (records[i].box[tail] - records[i].box[lead]) * sign;
      }
      gap = ((bounds[tail] - bounds[lead]) * sign - total) / (records.length - 1);
    }
    for (i = 0; i < records.length; i++) {
      var record = records[i], delta;
      if (distribute) {
        delta = next * sign - record.box[lead];
        next += (record.box[tail] - record.box[lead]) * sign + gap;
      } else if (a.action === 'middle' || a.action === 'center') {
        delta = (bounds[lead] + bounds[tail] - record.box[lead] - record.box[tail]) / 2;
      } else {
        var edge = a.action === 'bottom' || a.action === 'right' ? tail : lead;
        delta = bounds[edge] - record.box[edge];
      }
      record.item.translate(vertical ? 0 : delta, vertical ? delta : 0);
    }
    return {action: a.action, count: items.length, gap: distribute ? gap : null};
  }

  function visibleBox(item) {
    if (item.typename === 'GroupItem' && item.clipped) {
      for (var i = 0; i < item.pathItems.length; i++) {
        var mask = item.pathItems[i];
        if (mask.parent === item && mask.clipping) {
          var b = item.visibleBounds, m = mask.geometricBounds;
          return [Math.max(b[0], m[0]), Math.min(b[1], m[1]),
                  Math.min(b[2], m[2]), Math.max(b[3], m[3])];
        }
      }
    }
    return item.visibleBounds;
  }

  function boardIndex(d, value) {
    if (value === undefined || value === null) { return d.artboards.getActiveArtboardIndex(); }
    if (typeof value === 'string') {
      var board = named(d.artboards, value, '画板');
      for (var i = 0; i < d.artboards.length; i++) {
        if (d.artboards[i] === board) { return i; }
      }
    }
    if (typeof value !== 'number' || value % 1 || value < 1 || value > d.artboards.length) {
      throw new Error('画板编号从 1 开始，当前共 ' + d.artboards.length + ' 块');
    }
    return value - 1;
  }

  function artboards(d, a) {
    var boards = d.artboards, activeIndex = boards.getActiveArtboardIndex();
    var i, b, r, output = [];
    if (a.action === 'list') {
      for (i = 0; i < boards.length; i++) {
        b = boards[i]; r = b.artboardRect;
        output.push({index: i + 1, name: b.name, width: r[2] - r[0], height: r[1] - r[3],
                     active: i === activeIndex});
      }
      return {artboards: output};
    }
    if (a.action === 'add') {
      var name = required(a.name, 'name');
      if (named(boards, name, '画板', true)) { throw new Error('画板已存在：' + name); }
      var width = number(a.width, 'width', 1, 16000);
      var height = number(a.height, 'height', 1, 16000);
      r = boards[activeIndex].artboardRect;
      var x = r[2], y = r[1];
      for (i = 0; i < boards.length; i++) { x = Math.max(x, boards[i].artboardRect[2]); }
      x += 48;
      b = boards.add([x, y, x + width, y - height]);
      b.name = name;
      boards.setActiveArtboardIndex(boards.length - 1);
    } else {
      i = boardIndex(d, a.board); b = boards[i]; r = b.artboardRect;
      if (a.action === 'remove') {
        if (boards.length === 1) { throw new Error('至少保留一块画板'); }
        var removed = b.name;
        b.remove();
        return {removed: removed, count: boards.length};
      }
      if (a.action === 'activate') { boards.setActiveArtboardIndex(i); }
      if (a.action === 'update') {
        var w = a.width === undefined ? r[2] - r[0] : number(a.width, 'width', 1, 16000);
        var h = a.height === undefined ? r[1] - r[3] : number(a.height, 'height', 1, 16000);
        if (a.name && a.name !== b.name && named(boards, a.name, '画板', true)) {
          throw new Error('画板已存在：' + a.name);
        }
        if (a.width !== undefined || a.height !== undefined) { b.artboardRect = [r[0], r[1], r[0] + w, r[1] - h]; }
        if (a.name) { b.name = a.name; }
      }
    }
    r = b.artboardRect;
    return {name: b.name, width: r[2] - r[0], height: r[1] - r[3],
            active: boards[boards.getActiveArtboardIndex()] === b};
  }

  function palette(d, a) {
    var i;
    if (a.action === 'list') {
      var swatches = [], gradients = [];
      for (i = 0; i < d.swatches.length; i++) {
        var sw = d.swatches[i], color = sw.color;
        swatches.push({name: sw.name, type: color.typename,
                       model: color.typename === 'SpotColor' ? String(color.spot.colorType) : null});
      }
      for (i = 0; i < d.gradients.length; i++) { gradients.push(d.gradients[i].name); }
      return {swatches: swatches, gradients: gradients};
    }
    var name = required(a.name, 'name');
    if (a.action === 'gradient') {
      if (!(a.stops instanceof Array) || a.stops.length < 2 || a.stops.length > 24) {
        throw new Error('渐变需要 2 至 24 个色标');
      }
      var stops = [], last = -1;
      for (i = 0; i < a.stops.length; i++) {
        var spec = a.stops[i], position = number(spec.position, 'position', 0, 100);
        if (position < last) { throw new Error('色标按 position 递增填写'); }
        var stopColor = __AMI.color(spec.color);
        if (!stopColor || !/^(RGB|CMYK|Gray|Spot|Lab)Color$/.test(stopColor.typename)) {
          throw new Error('色标需要实色或全局色板');
        }
        var opacity = spec.opacity === undefined ? 100 : number(spec.opacity, 'opacity', 0, 100);
        stops.push({position: position, color: stopColor, opacity: opacity});
        last = position;
      }
      if (named(d.gradients, name, '渐变', true)) { throw new Error('渐变已存在：' + name); }
      var g = d.gradients.add();
      g.name = name;
      g.type = a.kind === 'radial' ? GradientType.RADIAL : GradientType.LINEAR;
      try {
        var refs = [g.gradientStops[0], g.gradientStops[1]];
        for (i = 2; i < stops.length; i++) { refs.push(g.gradientStops.add()); }
        for (i = 0; i < stops.length; i++) {
          refs[i].rampPoint = stops[i].position;
          refs[i].color = stops[i].color;
          refs[i].opacity = stops[i].opacity;
        }
      } catch (err) { g.remove(); throw err; }
      return {name: name, stops: g.gradientStops.length, type: String(g.type)};
    }
    var solid = __AMI.color(a.color);
    var expected = d.documentColorSpace === DocumentColorSpace.CMYK ? 'CMYKColor' : 'RGBColor';
    if (!solid || solid.typename !== expected) {
      throw new Error('全局色和专色必须使用与文档色彩模式一致的 ' + expected);
    }
    var spot = named(d.spots, name, '全局色', true), wasNew = !spot;
    if (!spot && named(d.swatches, name, '色板', true)) { throw new Error('色板名称已被占用：' + name); }
    if (spot && spot.colorType === ColorModel.REGISTRATION) { throw new Error('无法修改套版色'); }
    if (!spot) { spot = d.spots.add(); }
    try {
      spot.colorType = a.action === 'spot' ? ColorModel.SPOT : ColorModel.PROCESS;
      spot.color = solid;
      if (wasNew) { spot.name = name; }
    } catch (err2) { if (wasNew) { spot.remove(); } throw err2; }
    return {name: spot.name, action: a.action, model: String(spot.colorType)};
  }

  function namesOf(collection) {
    var names = [];
    for (var i = 0; i < collection.length; i++) { names.push(String(collection[i].name)); }
    return names;
  }

  var alignment = function (value) {
    if (value === 'center') { return Justification.CENTER; }
    if (value === 'right') { return Justification.RIGHT; }
    if (value === 'justify') { return Justification.FULLJUSTIFYLASTLINELEFT; }
    return Justification.LEFT;
  };

  function textFormat(d, a) {
    if (a.action === 'list_styles') {
      return {character: namesOf(d.characterStyles), paragraph: namesOf(d.paragraphStyles)};
    }
    var defining = a.action === 'define_character' || a.action === 'define_paragraph';
    var t = defining ? null : objects(d, [a.name], 1)[0];
    if (!defining && t.typename !== 'TextFrame') { throw new Error('目标不是文字对象'); }
    if (a.action === 'outline') {
      var source = a.keep_text ? t.duplicate() : t;
      var baseName = t.name;
      try {
        var result = source.createOutline();
        result.name = a.keep_text ? baseName + ' — outlines' : baseName;
        if (a.keep_text) { t.hidden = true; }
        return {name: result.name, source_hidden: Boolean(a.keep_text), type: result.typename};
      } catch (error) { if (a.keep_text) { try { source.remove(); } catch (ignored) {} } throw error; }
    }
    var font = a.font ? named(app.textFonts, a.font, '字体') : null;
    var charStyle = a.character_style ? named(d.characterStyles, a.character_style, '字符样式') : null;
    var paraStyle = a.paragraph_style ? named(d.paragraphStyles, a.paragraph_style, '段落样式') : null;
    if (a.size !== undefined) { number(a.size, 'size', 0.1, 1296); }
    if (a.leading !== undefined) { number(a.leading, 'leading', 0.1, 3000); }
    if (a.tracking !== undefined) { number(a.tracking, 'tracking', -1000, 10000); }
    if (a.space_after !== undefined) { number(a.space_after, 'space_after', 0, 1000); }
    var fill = a.color === undefined ? null : __AMI.color(a.color);
    if (a.color !== undefined && !fill) { throw new Error('文字颜色需要有效实色或色板'); }
    if (defining) {
      var isCharacter = a.action === 'define_character';
      var collection = isCharacter ? d.characterStyles : d.paragraphStyles;
      var styleName = required(a.name, 'name'), old = named(collection, styleName, '文字样式', true);
      if (old) { throw new Error('文字样式已存在：' + styleName); }
      var newStyle = collection.add(styleName);
      try {
        setTextAttributes(newStyle.characterAttributes, isCharacter ? null : newStyle.paragraphAttributes, a, font, fill);
      } catch (error) { newStyle.remove(); throw error; }
      return {name: newStyle.name, kind: isCharacter ? 'character' : 'paragraph'};
    }
    var range = t.textRange;
    if (paraStyle) { paraStyle.applyTo(range, true); }
    if (charStyle) { charStyle.applyTo(range, true); }
    var ca = range.characterAttributes, pa = range.paragraphAttributes;
    setTextAttributes(ca, pa, a, font, fill);
    return {name: t.name, size: ca.size, justification: String(pa.justification)};
  }

  function setTextAttributes(ca, pa, a, font, fill) {
    if (font) { ca.textFont = font; }
    if (a.size !== undefined) { ca.size = a.size; }
    if (a.leading !== undefined) { ca.autoLeading = false; ca.leading = a.leading; }
    if (a.tracking !== undefined) { ca.tracking = a.tracking; }
    if (pa && a.space_after !== undefined) { pa.spaceAfter = a.space_after; }
    if (pa && a.align !== undefined) { pa.justification = alignment(a.align); }
    if (fill) { ca.fillColor = fill; }
  }

  function appearance(d, a) {
    if (a.action === 'list') { return {styles: namesOf(d.graphicStyles)}; }
    var items = objects(d, a.items, 1);
    if (a.action === 'effect') {
      var radius = number(a.radius, 'radius', 0.1, 250);
      var effect, dict;
      if (a.effect === 'round_corners') {
        effect = 'Adobe Round Corners';
        dict = 'R radius ' + radius;
      } else if (a.effect === 'gaussian_blur') {
        effect = 'Adobe Gaussian Blur';
        dict = 'R blurriness ' + radius;
      } else {
        throw new Error('请选择 round_corners 或 gaussian_blur');
      }
      var xml = '<LiveEffect name="' + effect + '"><Dict data="' + dict + ' "/></LiveEffect>';
      for (var j = 0; j < items.length; j++) { items[j].applyEffect(xml); }
      return {action: a.action, effect: a.effect, items: a.items};
    }
    var preset = named(d.graphicStyles, required(a.style, 'style'), '图形样式');
    for (var i = 0; i < items.length; i++) {
      if (a.action === 'merge') { preset.mergeTo(items[i]); }
      else { preset.applyTo(items[i]); }
    }
    return {action: a.action, style: preset.name, items: a.items};
  }

  function printSetup(d, a) {
    if (a.action === 'overprint') {
      var items = objects(d, a.items, 1), i;
      if (typeof a.fill !== 'boolean' && typeof a.stroke !== 'boolean') {
        throw new Error('请提供 fill 或 stroke 的叠印开关');
      }
      for (i = 0; i < items.length; i++) {
        if (items[i].typename !== 'PathItem') { throw new Error('叠印设置需要路径对象'); }
      }
      for (i = 0; i < items.length; i++) {
        if (typeof a.fill === 'boolean') { items[i].fillOverprint = a.fill; }
        if (typeof a.stroke === 'boolean') { items[i].strokeOverprint = a.stroke; }
      }
      return {items: a.items, fill: a.fill, stroke: a.stroke};
    }
    if (a.action === 'raster') {
      var dpi = number(a.dpi, 'dpi', 72, 2400);
      d.rasterEffectSettings.resolution = dpi;
      if (Math.abs(d.rasterEffectSettings.resolution - dpi) > 0.01) {
        throw new Error('当前 Illustrator 版本未接受栅格效果分辨率设置');
      }
    }
    var presets = [];
    for (var j = 0; j < app.PDFPresetsList.length; j++) { presets.push(String(app.PDFPresetsList[j])); }
    return {color_mode: d.documentColorSpace === DocumentColorSpace.CMYK ? 'CMYK' : 'RGB',
            raster_effects_dpi: d.rasterEffectSettings.resolution, pdf_presets: presets};
  }

  function preview(d, path, a) {
    var boards = d.artboards, previous = boards.getActiveArtboardIndex();
    var index = boardIndex(d, a.board), board = boards[index], r = board.artboardRect;
    var maxSide = Math.max(r[2] - r[0], r[1] - r[3]);
    var scale = Math.min(100, a.max_side * 100 / maxSide);
    var opts = new ExportOptionsPNG24(), file = new File(path);
    opts.antiAliasing = true;
    opts.transparency = true;
    opts.artBoardClipping = true;
    try {
      if (index !== previous) { boards.setActiveArtboardIndex(index); }
      for (var i = 0; i < 3; i++) {
        opts.horizontalScale = scale;
        opts.verticalScale = scale;
        d.exportFile(file, ExportType.PNG24, opts);
        if (file.exists && file.length <= a.max_bytes) { break; }
        if (file.exists) { file.remove(); }
        scale *= 0.6;
      }
    } finally {
      if (index !== previous) { boards.setActiveArtboardIndex(previous); }
    }
    if (!file.exists) { throw new Error('无法在大小限制内生成预览'); }
    return {artboard: board.name, index: index + 1, bytes: file.length};
  }

  return {
    ai_layers: layers, ai_groups: groups, ai_arrange: arrange, ai_pathfinder: pathfinder,
    ai_artboards: artboards, ai_palette: palette, ai_text_format: textFormat,
    ai_appearance: appearance, ai_print: printSetup, preview: preview
  };
})();
