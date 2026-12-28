import java.io.*;
import java.awt.Polygon;
import java.lang.reflect.*;
import java.nio.file.*;
// Reflection allows compiling without redistributing ImageJ. Uses the user's own Fiji ij.jar.
public class NativeMaxima {
 public static void main(String[] args) throws Exception {
  byte[] pixels=Files.readAllBytes(Paths.get(args[0]));
  int w=Integer.parseInt(args[1]), h=Integer.parseInt(args[2]);
  if(pixels.length!=w*h) throw new IllegalArgumentException("Invalid raster size");
  Class<?> ip=Class.forName("ij.process.ImageProcessor"), bp=Class.forName("ij.process.ByteProcessor"), mf=Class.forName("ij.plugin.filter.MaximumFinder");
  Object img=bp.getConstructor(int.class,int.class,byte[].class,java.awt.image.ColorModel.class).newInstance(w,h,pixels,null);
  Object finder=mf.getConstructor().newInstance();
  Polygon p=(Polygon)mf.getMethod("getMaxima",ip,double.class,boolean.class,boolean.class).invoke(finder,img,Double.parseDouble(args[3]),Boolean.parseBoolean(args[4]),Boolean.parseBoolean(args[5]));
  try(PrintWriter out=new PrintWriter(args[6],"UTF-8")) { if(p!=null)for(int i=0;i<p.npoints;i++)out.println(p.ypoints[i]+","+p.xpoints[i]); }
 }
}
